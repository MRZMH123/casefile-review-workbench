"""独立 CPU 进程，Paddle/PDFium 原生库与工作台隔离。"""
import json
import os
import sys
from contextlib import closing
from pathlib import Path

os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"]="True"
os.environ["OMP_NUM_THREADS"]="2"
import numpy as np
import pypdfium2 as pdfium
from paddleocr import SealRecognition

def detect(pdf, output):
    opts = {}
    for role, name in {"layout_detection":"PP-DocLayout-S", "seal_text_detection":"PP-OCRv4_mobile_seal_det",
                       "text_recognition":"PP-OCRv4_mobile_rec"}.items():
        opts[role+"_model_name"]=name
        opts[role+"_model_dir"]=str(Path("models")/(name+"_infer"))
    engine=SealRecognition(use_doc_orientation_classify=False,use_doc_unwarping=False,use_layout_detection=True,
                           device="cpu",enable_mkldnn=False,cpu_threads=2,**opts)
    seals=[]
    with closing(pdfium.PdfDocument(pdf)) as doc:
        pages=len(doc)
        for i in range(pages):
            with closing(doc[i]) as page:
                scale=min(1.8, 3000/max(page.get_size()))
                with closing(page.render(scale=scale,rev_byteorder=True,draw_annots=True)) as bitmap:
                    image=bitmap.to_pil().convert("RGB")
            w,h=image.size
            result,=engine.predict(np.ascontiguousarray(np.asarray(image)[:,:,::-1]))
            data=result.json["res"]
            boxes=[b for b in data["layout_det_res"]["boxes"] if b["label"]=="seal"]
            readings=data["seal_res_list"]
            if len(boxes)!=len(readings):
                raise RuntimeError("印章框与章文数不一致")
            if boxes:
                image.save(output/f"page-{i+1}.jpg",quality=91)
            for n,(box,rec) in enumerate(zip(boxes,readings),1):
                x1,y1,x2,y2=box["coordinate"]
                rect=[round(max(0,min(1,v)),6) for v in (x1/w,y1/h,x2/w,y2/h)]
                seals.append(dict(id=f"p{i+1}-s{n}",page=i+1,number=n,box=rect,score=float(box["score"]),
                                  texts=rec["rec_texts"],status="待核章文"))
    (output/"result.json").write_text(json.dumps(dict(pages=pages,seals=seals,model="PP-DocLayout-S / PP-OCRv4 mobile seal")),encoding="utf8")

if __name__=="__main__":
    detect(Path(sys.argv[1]),Path(sys.argv[2]))

