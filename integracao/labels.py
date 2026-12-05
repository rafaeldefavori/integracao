from io import BytesIO
import math
from typing import Literal
from pydantic import BaseModel, Field
from fastapi import HTTPException


class Layout(BaseModel):
    modelo: Literal["0718","0925","zebra"] = "0718"
    rotacao_zebra: Literal[0,90,270] = 90
    esquerda: float = Field(ge=0, le=40, allow_inf_nan=False)
    topo: float = Field(ge=0, le=40, allow_inf_nan=False)
    intervalo_x: float = Field(ge=0, le=15, allow_inf_nan=False)
    intervalo_y: float = Field(ge=0, le=15, allow_inf_nan=False)
    posicao: int = Field(ge=1,le=225)


def pdf(exams, layout, make_image=None):
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    if make_image is None:
        from PIL import Image
        from pylibdmtx.pylibdmtx import encode
        def make_image(exam):
            code = encode(exam.encode("ascii"))
            return Image.frombytes("RGB",(code.width,code.height),code.pixels)
    cols,rows,w,h = {"0718":(7,18,26,15),"0925":(9,25,20,10),"zebra":(3,1,33,19)}[layout.modelo]
    roll = layout.modelo == "zebra"
    width,height = (layout.esquerda+cols*w+(cols-1)*layout.intervalo_x,layout.topo+h+layout.intervalo_y) if roll else (210,297)
    if (layout.posicao>cols*rows or layout.esquerda+cols*w+(cols-1)*layout.intervalo_x>width+.001
            or layout.topo+rows*h+(rows-1)*layout.intervalo_y>height+.001):
        raise HTTPException(422,"As margens, os intervalos ou a posição inicial excedem o modelo.")
    buffer=BytesIO()
    canvas=Canvas(buffer,pagesize=(width*mm,height*mm))
    canvas.setTitle("Etiquetas de exames IAP")
    for index, exam in enumerate(exams, layout.posicao-1):
        if index and index % (cols*rows)==0:
            canvas.showPage()
        row,col=divmod(index%(rows*cols),cols)
        x=(layout.esquerda+col*(w+layout.intervalo_x))*mm
        y=(height-layout.topo-row*(h+layout.intervalo_y)-h)*mm
        canvas.saveState()
        canvas.translate(x,y)
        angle = layout.rotacao_zebra if roll else 0
        if angle:
            if angle == 90:
                canvas.translate(w*mm,0)
            else:
                canvas.translate(0,h*mm)
            canvas.rotate(angle)
            # Após girar, a área útil passa a medir 19 × 33 mm.
            size=(h-2)*mm
            canvas.drawImage(ImageReader(make_image(exam)),(h*mm-size)/2,11*mm,size,size)
            space=(h-1.6)*mm
            font=min(11,space/canvas.stringWidth(exam,"Helvetica-Bold",1))
            canvas.setFont("Helvetica-Bold",font)
            canvas.drawCentredString(h*mm/2,6.5*mm,exam)
        else:
            size=min(h-0.8,w*0.48)*mm
            canvas.drawImage(ImageReader(make_image(exam)),.3*mm,(h*mm-size)/2,size,size)
            space=w*mm-size-1.4*mm
            font=min(9.0, math.floor(10*space/canvas.stringWidth(exam,"Helvetica-Bold",10)*10)/10)
            canvas.setFont("Helvetica-Bold",font)
            canvas.drawCentredString(size+.6*mm+space/2,(h*mm-font*.7)/2,exam)
        canvas.restoreState()
    canvas.save()
    return buffer.getvalue()
