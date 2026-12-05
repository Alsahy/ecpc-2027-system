import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path


FILES = [
    Path("trainee-dashboard.html"),
    Path("team-dashboard.html"),
    Path("coach-x7k9m2.html"),
]


class InlineScriptParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self._current = None
        self._type = ""

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "script":
            return
        attributes = dict(attrs)
        script_type = attributes.get("type", "").lower()
        if script_type and script_type not in (
            "text/javascript",
            "application/javascript",
            "module",
        ):
            self._current = None
            return
        self._current = []
        self._type = script_type

    def handle_data(self, data):
        if self._current is not None:
            self._current.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._current is not None:
            source = "".join(self._current)
            if source.strip():
                self.scripts.append(source)
            self._current = None


def main():
    checked = 0
    with tempfile.TemporaryDirectory() as directory:
        for html_path in FILES:
            parser = InlineScriptParser()
            parser.feed(html_path.read_text(encoding="utf-8"))
            for index, source in enumerate(parser.scripts, start=1):
                script_path = Path(directory) / f"{html_path.stem}-{index}.js"
                script_path.write_text(source, encoding="utf-8")
                subprocess.run(
                    ["node", "--check", str(script_path)],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                checked += 1
    print(f"Validated {checked} inline JavaScript blocks.")


if __name__ == "__main__":
    main()
