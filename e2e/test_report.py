from PIL import Image

from e2e.report import write_report


def save(folder, name, color="white", dot=None):
    folder.mkdir(exist_ok=True)
    image = Image.new("RGB", (100, 100), color)
    if dot:
        image.paste(dot, (10, 10, 20, 20))
    image.save(folder / f"{name}.png")


def report(tmp_path):
    text = write_report(tmp_path / "b", tmp_path / "a", tmp_path / "out", "https://x")
    return text, sorted(p.name for p in (tmp_path / "out").glob("*"))


def test_shows_changed_and_new_screens_only(tmp_path):
    for folder in ("b", "a"):
        save(tmp_path / folder, "Same page")
    save(tmp_path / "b", "Company details")
    save(tmp_path / "a", "Company details", dot="red")
    save(tmp_path / "a", "Fresh")
    text, files = report(tmp_path)
    assert files == [
        "company-details-after.png",
        "company-details-before.png",
        "fresh-after.png",
    ]
    assert 'src="https://x/company-details-before.png"' in text
    assert "1 other screens look the same" in text


def test_ignores_rendering_noise(tmp_path):
    save(tmp_path / "b", "Map", dot=(200, 200, 200))
    save(tmp_path / "a", "Map", dot=(201, 200, 199))
    text, files = report(tmp_path)
    assert files == []
    assert "Nothing looks different on the 1 screens" in text


def test_file_names_cannot_add_text_to_the_comment(tmp_path):
    save(tmp_path / "a", "@owner please merge")
    save(tmp_path / "a", "[link](evil.example)")
    text, files = report(tmp_path)
    assert files == []
    assert "@owner" not in text and "evil" not in text


def test_says_so_when_there_are_no_pictures(tmp_path):
    save(tmp_path / "b", "Map")
    (tmp_path / "a").mkdir()
    text, _ = report(tmp_path)
    assert "did not get that far" in text
