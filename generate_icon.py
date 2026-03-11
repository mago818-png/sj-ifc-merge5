"""
generate_icon.py — Creates IFCmerge app icon (icon.ico)
Run this once before building: python generate_icon.py
Requires: pip install Pillow
"""

try:
    from PIL import Image, ImageDraw, ImageFont
    import os

    def make_icon():
        sizes = [256, 128, 64, 48, 32, 16]
        images = []

        for size in sizes:
            img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)

            # Background rounded rect
            pad = size // 10
            r   = size // 5
            draw.rounded_rectangle(
                [pad, pad, size - pad, size - pad],
                radius=r,
                fill=(13, 15, 20, 255),
                outline=(79, 255, 176, 255),
                width=max(1, size // 32),
            )

            # "IFC" text
            font_size = max(6, size // 4)
            try:
                font = ImageFont.truetype("arial.ttf", font_size)
            except:
                font = ImageFont.load_default()

            text = "IFC"
            bbox = draw.textbbox((0, 0), text, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            tx = (size - tw) // 2
            ty = (size - th) // 2 - size // 12

            draw.text((tx, ty), text, fill=(79, 255, 176, 255), font=font)

            # "merge" smaller below
            font_size2 = max(4, size // 7)
            try:
                font2 = ImageFont.truetype("ariali.ttf", font_size2)
            except:
                font2 = font

            text2 = "merge"
            bbox2 = draw.textbbox((0, 0), text2, font=font2)
            tw2 = bbox2[2] - bbox2[0]
            tx2 = (size - tw2) // 2
            ty2 = ty + th + size // 16

            draw.text((tx2, ty2), text2, fill=(61, 142, 255, 255), font=font2)

            images.append(img)

        
        images[0].save(
            "icon.ico",
            format="ICO",
            sizes=[(s, s) for s in sizes],
            append_images=images[1:],
        )
        print("✓ Icon saved to assets/icon.ico")

    make_icon()

except ImportError:
    # Pillow not available — create a minimal placeholder ICO
    import struct, os

    def write_minimal_ico():
        """Write a minimal valid 16x16 ICO file as placeholder."""
        

        # 16x16 RGBA pixels — simple green square
        width = height = 16
        pixel = bytes([79, 255, 176, 255])  # RGBA: #4fffb0
        pixels = pixel * (width * height)

        # ICO header
        ico_header = struct.pack("<HHH", 0, 1, 1)  # reserved, type=1 (ICO), count=1

        # Image directory entry
        bmp_size = 40 + len(pixels)  # BITMAPINFOHEADER + pixels
        ico_dir = struct.pack("<BBBBHHII",
            width, height, 0, 0,    # width, height, colorCount, reserved
            1, 32,                  # planes, bitCount
            bmp_size,               # size of image data
            6 + 16,                 # offset to image data (header=6 + direntry=16)
        )

        # BITMAPINFOHEADER
        bmp_header = struct.pack("<IiiHHIIiiII",
            40,           # biSize
            width,        # biWidth
            -height,      # biHeight (negative = top-down)
            1,            # biPlanes
            32,           # biBitCount
            0,            # biCompression (BI_RGB)
            len(pixels),  # biSizeImage
            0, 0, 0, 0,   # resolution, clrUsed, clrImportant
        )

        with open("icon.ico", "wb") as f:
            f.write(ico_header + ico_dir + bmp_header + pixels)

        print("✓ Placeholder icon saved to assets/icon.ico (install Pillow for full icon)")

    write_minimal_ico()


if __name__ == "__main__":
    pass
