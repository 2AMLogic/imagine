"""Exercise EXIF handling through the fit CLI with a real ImageMagick render."""

import random
import shutil

import pytest
from PIL import ExifTags, Image, ImageOps

from imagine import cli

pytestmark = pytest.mark.skipif(shutil.which("magick") is None, reason="requires ImageMagick 7")

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)


def write_photo(path, orientation, textured=False):
    # Upright, the middle half has green on the left above a full blue band.
    photo = Image.new("RGB", (80, 160), RED)
    photo.paste(GREEN, (0, 40, 40, 80))
    photo.paste(BLUE, (0, 80, 80, 120))
    if textured:
        noise = random.Random(106).randbytes(80 * 40 * 3)
        photo.paste(Image.frombytes("RGB", (80, 40), noise), (0, 120))

    exif = Image.Exif()
    if orientation is not None:
        exif[ExifTags.Base.Orientation] = orientation
        storage_transform = {6: Image.Transpose.ROTATE_90, 2: Image.Transpose.FLIP_LEFT_RIGHT}
        photo = photo.transpose(storage_transform[orientation])
    photo.save(path, exif=exif, quality=95, subsampling=0)


def assert_upright(image, size):
    image.load()
    assert image.size == size
    assert image.getexif().get(ExifTags.Base.Orientation, 1) == 1
    assert ImageOps.exif_transpose(image).size == size


def assert_color(image, point, expected):
    # Allow for JPEG compression and palette quantization.
    assert image.getpixel(point) == pytest.approx(expected, abs=15)


@pytest.mark.parametrize("orientation", [6, 2, None], ids=["rotated", "mirrored", "untagged"])
@pytest.mark.parametrize("mode", ["contain", "cover"])
@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_fit_upright_canvas(tmp_path, orientation, mode, suffix):
    src = tmp_path / "phone.jpg"
    out = tmp_path / f"fit{suffix}"
    write_photo(src, orientation)
    assert cli.main(["fit", str(src), "--size", "80x64", "--mode", mode, "-o", str(out)]) == 0

    with Image.open(out) as image:
        assert_upright(image, (80, 64))
        rgb = image.convert("RGB")
        if mode == "contain":
            # The 32x64 image occupies x=24..55, with equal padding on either side.
            for point in [(20, 24), (60, 24)]:
                if suffix == ".png":
                    assert image.convert("RGBA").getpixel(point)[3] == 0
                else:
                    assert_color(rgb, point, (255, 255, 255))
            assert_color(rgb, (28, 24), GREEN)
            assert_color(rgb, (52, 24), RED)
            assert_color(rgb, (28, 40), BLUE)
        else:
            # Center-cropping removes 48 rows from each end, with blue starting at y=32.
            assert_color(rgb, (8, 4), GREEN)
            assert_color(rgb, (72, 4), RED)
            assert_color(rgb, (8, 28), GREEN)
            assert_color(rgb, (8, 36), BLUE)
            assert_color(rgb, (72, 60), BLUE)


def test_fit_budget_only_orients_before_png8(tmp_path):
    src = tmp_path / "phone.jpg"
    write_photo(src, 6, textured=True)
    for budget in (64, 8):
        out = tmp_path / f"fit-{budget}.png"
        assert cli.main(["fit", str(src), "--max-kb", str(budget), "-o", str(out)]) == 0
        assert out.stat().st_size <= budget * 1024
        with Image.open(out) as image:
            assert_upright(image, (80, 160))
            if budget == 64:
                assert image.mode == "RGB"
                assert out.stat().st_size > 8 * 1024  # The tighter budget must re-encode.
            else:
                assert image.mode == "P"
            rgb = image.convert("RGB")
            assert_color(rgb, (20, 60), GREEN)
            assert_color(rgb, (60, 60), RED)
            assert_color(rgb, (20, 100), BLUE)
