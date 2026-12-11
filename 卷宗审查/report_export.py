"""按网页报告中的段落、列标题和单元格导出 Markdown、Word 和 PDF。"""
import os
import re
import shutil
import subprocess
from html import escape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


def metadata(view):
    return "　".join(filter(None,[view["docket"],view["case_type"],"案件 " + view["case_id"],f"版本 {view['revision']}"]))


def markdown_report(view):
    def literal(value):
        value = escape(str(value), quote=False).replace("\\", "&#92;").replace("|", "&#124;")
        value = re.sub(r"([`*_\[\]~])", r"\\\1", value)
        return re.sub(r"^(\s*)([#=+\-]|\d+[.)])", lambda m: m[1] + m[2][:-1] + "\\" + m[2][-1], value)

    def inline(value):
        return "<br>".join(literal(line) for line in str(value).splitlines())

    def row(values):
        return "| " + " | ".join(inline(v) for v in values) + " |"

    parts = ["# " + inline(view["title"]), inline(metadata(view))]
    for block in view["blocks"]:
        if "heading" in block:
            parts.append("## " + inline(block["heading"]))
        elif "text" in block:
            parts.append(inline(block["text"]))
        else:
            if block["title"]:
                parts.append("### " + inline(block["title"]))
            headers = block["headers"]
            rows = block["rows"] or [["暂无记录", *([""] * (len(headers) - 1))]]
            parts.append("\n".join([row(headers), "| " + " | ".join(["---"] * len(headers)) + " |",
                                    *(row(values) for values in rows)]))
    return "\n\n".join(parts) + "\n"


def docx_report(view):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ET.register_namespace("w",ns)
    def tag(name):
        return "{" + ns + "}" + name
    def child(node,name,**attrs):
        return ET.SubElement(node,tag(name),{tag(k):str(v) for k,v in attrs.items()})
    root = ET.Element(tag("document"))
    body = child(root,"body")
    def paragraph(parent,text,size=20,bold=False,center=False,heading=False,cell=False):
        p = child(parent,"p")
        props = child(p,"pPr")
        if heading or (cell and bold):
            child(props,"keepNext")
        child(props,"spacing",before=180 if heading else 0,after=35 if cell else 80)
        if center:
            child(props,"jc",val="center")
        run = child(p,"r")
        style = child(run,"rPr")
        face = "黑体" if bold else "宋体"
        child(style,"rFonts",ascii=face,eastAsia=face,hAnsi=face)
        if bold:
            child(style,"b")
        child(style,"sz",val=size)
        for i,line in enumerate(str(text).split("\n")):
            if i:
                child(run,"br")
            child(run,"t").text = "".join(c for c in line if ord(c)>=32 or c=="\t")
    paragraph(body,view["title"],36,True,True,True)
    paragraph(body,metadata(view),20,center=True)
    for block in view["blocks"]:
        if "heading" in block:
            paragraph(body,block["heading"],28,True,heading=True)
        elif "text" in block:
            paragraph(body,block["text"])
        else:
            if block["title"]:
                paragraph(body,block["title"],22,True,heading=True)
            tbl = child(body,"tbl")
            pr = child(tbl,"tblPr")
            child(pr,"tblW",w=10200,type="dxa")
            borders = child(pr,"tblBorders")
            for side in ("top","left","bottom","right","insideH","insideV"):
                child(borders,side,val="single",sz=4,color="999999")
            child(pr,"tblLayout",type="fixed")
            grid = child(tbl,"tblGrid")
            proportions = block.get("widths") or [1] * len(block["headers"])
            widths = [round(10200 * part / sum(proportions)) for part in proportions]
            for width in widths:
                child(grid,"gridCol",w=width)
            for idx,values in enumerate([block["headers"],*(block["rows"] or [["暂无记录"]])]):
                row = child(tbl,"tr")
                row_props = child(row,"trPr")
                child(row_props,"cantSplit")
                if idx==0:
                    child(row_props,"tblHeader")
                for col, value in enumerate(values):
                    tc = child(row,"tc")
                    props = child(tc,"tcPr")
                    span = len(block["headers"]) if len(values)==1 else 1
                    child(props,"tcW",w=sum(widths[col:col+span]),type="dxa")
                    if span>1:
                        child(props,"gridSpan",val=span)
                    if idx==0:
                        child(props,"shd",fill="F0F0F0",val="clear")
                    paragraph(tc,value,18 if idx==0 else 17,idx==0,cell=True)
    sec = child(body,"sectPr")
    child(sec,"pgSz",w=12240,h=15840)
    child(sec,"pgMar",top=1020,right=1020,bottom=1020,left=1020,header=720,footer=720,gutter=0)
    data = BytesIO()
    with ZipFile(data,"w",ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        package.writestr("_rels/.rels",'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        package.writestr("word/document.xml",ET.tostring(root,encoding="utf-8",xml_declaration=True))
    return data.getvalue()


def pdf_report(view):
    candidates = [Path(os.environ.get(key,".")) / rel for key in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA")
                  for rel in ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe")]
    engine = next((str(p) for p in candidates if p.is_file()),None) or shutil.which("chromium") or shutil.which("google-chrome")
    if not engine:
        raise RuntimeError("本机缺少 PDF 排版引擎。可使用网页上的“打印／另存 PDF”。")
    style = (Path(__file__).parent / "web" / "report.css").read_text(encoding="utf-8")
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>',style,'</style><main class="report-paper">',
             '<h1>'+escape(view["title"])+'</h1><p class="paper-meta">'+escape(metadata(view))+'</p>']
    for b in view["blocks"]:
        if "heading" in b:
            parts.append("<h2>"+escape(b["heading"])+"</h2>")
        elif "text" in b:
            parts.append("<p>"+escape(b["text"])+"</p>")
        else:
            if b["title"]:
                parts.append("<h3>"+escape(b["title"])+"</h3>")
            parts.append("<table>")
            if b.get("widths"):
                parts.append("<colgroup>"+"".join(f'<col style="width:{w}%">' for w in b["widths"])+"</colgroup>")
            parts.append("<thead><tr>"+"".join("<th>"+escape(s)+"</th>" for s in b["headers"])+"</tr></thead><tbody>")
            for row in b["rows"]:
                parts.append("<tr>"+"".join("<td>"+escape(s)+"</td>" for s in row)+"</tr>")
            if not b["rows"]:
                parts.append(f'<tr><td colspan="{len(b["headers"])}">暂无记录</td></tr>')
            parts.append("</tbody></table>")
    with TemporaryDirectory(prefix="evidence-report-") as work:
        html,output = Path(work,"report.html"),Path(work,"report.pdf")
        html.write_text("".join(parts)+"</main></html>",encoding="utf-8")
        try:
            subprocess.run([engine,"--headless","--disable-gpu","--disable-extensions","--disable-background-networking",
                            "--no-first-run","--no-pdf-header-footer","--user-data-dir="+str(Path(work,"profile")),
                            "--print-to-pdf="+str(output),html.as_uri()],timeout=90,check=True,
                           capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            result = output.read_bytes()
            if result.startswith(b"%PDF-"):
                return result
        except (OSError,subprocess.SubprocessError):
            pass
        raise RuntimeError("PDF 排版未完成，请重试或使用“打印／另存 PDF”。")
