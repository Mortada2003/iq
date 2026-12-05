"""Generate the menu QR code.  Usage:  python3 make_qr.py [URL]
Requires:  pip install qrcode
"""
import sys
import qrcode
import qrcode.image.svg

URL = sys.argv[1] if len(sys.argv) > 1 else "https://mortada2003.github.io/iq/cafe-menu/"

qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H, border=2)
qr.add_data(URL)
qr.make(fit=True)
qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).save("qr.svg")
qr.make_image(fill_color="#4a2716", back_color="white").save("qr.png")
print("QR saved for:", URL)
