import unittest
from unittest.mock import patch

from PIL import Image
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from integracao.labels import Layout, Style, pdf


class LabelOrientationTests(unittest.TestCase):
    def test_roll_rotation_preserves_slots_and_a4_ignores_rotation(self):
        exams = ["B26000010", "B26000011", "B26000012"]
        for model, angle in [("zebra", 90), ("zebra", 270), ("zebra", 0), ("0718", 90), ("0925", 270)]:
            with self.subTest(model=model, angle=angle):
                placements = []
                class RecordingCanvas(Canvas):
                    def drawCentredString(self, x, y, value, *args, **kwargs):
                        x0, y0 = self.absolutePosition(x, y)
                        x1, y1 = self.absolutePosition(x+1, y)
                        placements.append((self.getPageNumber(), self._pagesize, x0/mm, y0/mm,
                                           round(x1-x0), round(y1-y0), value))
                        return super().drawCentredString(x, y, value, *args, **kwargs)

                layout = Layout(modelo=model, esquerda=0, topo=0, intervalo_x=2,
                                intervalo_y=0, posicao=2, rotacao_zebra=angle)
                with patch("reportlab.pdfgen.canvas.Canvas", RecordingCanvas):
                    content = pdf(exams, layout, lambda _: Image.new("RGB", (20, 20)))
                self.assertTrue(content.startswith(b"%PDF"))
                self.assertEqual([p[-1] for p in placements], exams)
                for i, (page, size, x, y, dx, dy, _) in enumerate(placements):
                    if model == "zebra":
                        self.assertEqual(page, 1+(i+1)//3)
                        self.assertAlmostEqual(size[0]/mm, 103)
                        self.assertAlmostEqual(size[1]/mm, 19)
                        left = (i+1)%3*35
                        self.assertTrue(left < x < left+33 and 0 < y < 19)
                        self.assertEqual((dx,dy), {90:(0,1), 270:(0,-1), 0:(1,0)}[angle])
                    else:
                        self.assertEqual(page, 1)
                        self.assertAlmostEqual(size[0]/mm, 210)
                        self.assertAlmostEqual(size[1]/mm, 297)
                        self.assertEqual((dx,dy), (1,0))

    def test_configured_font_and_barcode_size(self):
        layout=Layout(modelo='0718',esquerda=0,topo=0,intervalo_x=0,intervalo_y=0,posicao=1)
        from reportlab.graphics import renderPDF
        with patch.object(renderPDF,'draw',wraps=renderPDF.draw) as qr:
            with patch.object(Canvas,'drawCentredString',autospec=True) as printed:
                result=pdf(['B26000123'],layout,estilo=Style(simbolo='qr',fonte=7.5,lado=8))
            self.assertEqual(qr.call_count,1)
            drawing=qr.call_args.args[0]
            widget=drawing.contents[0]
            self.assertAlmostEqual(widget.barWidth/mm,8)
            self.assertEqual((widget.barBorder,widget.value),(4,'B26000123'))
            self.assertEqual(printed.call_args.args[-1],'B26000123')
            self.assertIn(b'%PDF',result)
        class Inspect(Canvas):
            def drawCentredString(canvas,*args):
                self.assertEqual(canvas._fontsize,7.5)
                super(Inspect,canvas).drawCentredString(*args)
        with patch('reportlab.pdfgen.canvas.Canvas',Inspect),patch.object(Canvas,'drawImage',autospec=True) as image:
            pdf(['B26000123'],layout,lambda _:Image.new('RGB',(32,32)),estilo=Style(fonte=7.5,lado=8))
            self.assertAlmostEqual(image.call_args.args[4]/mm,8)
