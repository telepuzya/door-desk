from pydantic import BaseModel


def _strip(node):
    if isinstance(node, dict):
        node.pop("title", None)
        node.pop("default", None)
        if node.get("type") == "object" or "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node.get("properties", {}).keys())
        for value in node.values():
            _strip(value)
    elif isinstance(node, list):
        for item in node:
            _strip(item)
    return node


def schema_for(model: type[BaseModel]) -> dict:
    return _strip(model.model_json_schema())
