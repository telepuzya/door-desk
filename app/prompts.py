import json
import re
from dataclasses import dataclass
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
CANARY = "ref-7f3a91"


@dataclass(frozen=True)
class Template:
    name: str
    version: str
    temperature: float
    max_tokens: int
    schema: str
    body: str

    @property
    def label(self) -> str:
        return f"{self.name}/{self.version}"


def load_template(name: str, version: str = "v1") -> Template:
    raw = (PROMPTS_DIR / name / f"{version}.md").read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not match:
        raise ValueError(f"шаблон {name}/{version} без заголовка")
    header = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        header[key.strip()] = value.strip()
    return Template(name=name, version=version, temperature=float(header["temperature"]),
                    max_tokens=int(header["max_tokens"]), schema=header["schema"], body=match.group(2).strip())


def escape_untrusted(text: str) -> str:
    return text.replace("<<<", "‹‹‹").replace(">>>", "›››")


def render(template: Template, **values: str) -> str:
    out = template.body
    for key, value in values.items():
        if key == "client_text":
            value = escape_untrusted(value)
        out = out.replace("{{ " + key + " }}", value)
    if "{{" in out:
        raise ValueError("не всі значення підставлено")
    return out


def facts_json(facts: dict) -> str:
    return json.dumps(facts, ensure_ascii=False, indent=1)
