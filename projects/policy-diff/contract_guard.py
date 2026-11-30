"""Check directional compatibility of a deliberately small OpenAPI 3.0 profile."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import sys

METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
DOC = {"title", "description", "summary", "example", "examples", "deprecated"}
SCALARS = {"string": str, "integer": int, "boolean": bool}
MAX_BYTES = 1024 * 1024

class InputError(ValueError):
    pass

@dataclass(frozen=True, order=True)
class Change:
    location: str
    kind: str
    detail: str

def need(condition, where, message):
    if not condition:
        raise InputError(f"{where}: {message}")

def fields(value, allowed, where):
    need(isinstance(value, dict), where, "expected object")
    extras = set(value) - allowed - DOC
    need(not extras, where, f"unsupported field(s): {', '.join(sorted(extras))}")

def schema(value, where, depth=0):
    need(depth <= 25, where, "schema nesting exceeds 25")
    fields(value, {"type", "enum", "properties", "additionalProperties", "required", "items"}, where)
    t = value.get("type")
    need(isinstance(t, str) and t in {*SCALARS, "object", "array"}, where, "unsupported or missing schema type")
    if t in SCALARS:
        need(not (set(value) & {"properties", "required", "items", "additionalProperties"}), where, "field does not apply to a scalar")
        if "enum" in value:
            enum = value["enum"]
            need(isinstance(enum, list) and enum and all(type(v) is SCALARS[t] for v in enum), where,
                 "enum must be a nonempty array of values matching the scalar type")
            need(len(set(enum)) == len(enum), where, "duplicate enum members")
    elif t == "array":
        need(not (set(value) & {"enum", "properties", "required", "additionalProperties"}), where, "field does not apply to an array")
        schema(value.get("items"), where + "/items", depth + 1)
    else:
        need(not (set(value) & {"enum", "items"}), where, "field does not apply to an object")
        need(value.get("additionalProperties") is False, where, "profile requires explicit additionalProperties: false")
        props = value.get("properties", {})
        req = value.get("required", [])
        need(isinstance(props, dict), where, "properties must be an object")
        need(isinstance(req, list) and all(isinstance(p, str) and p in props for p in req)
             and len(set(req)) == len(req), where, "required names must be unique declared properties")
        for name, sub in props.items():
            schema(sub, property_path(where, name), depth + 1)

def property_path(where, name):
    return where + "/properties/" + name.replace("~", "~0").replace("/", "~1")

def content(value, where):
    fields(value, {"application/json"}, where)
    need("application/json" in value, where, "only application/json content is supported")
    item = value["application/json"]
    fields(item, {"schema"}, where + "/application/json")
    sub = item.get("schema")
    schema(sub, where + "/application/json/schema")
    return sub

def read_contract(doc):
    fields(doc, {"openapi", "info", "paths"}, "document")
    ver = doc.get("openapi")
    need(isinstance(ver, str) and re.fullmatch(r"3\.0\.\d+", ver) is not None, "document", "expected OpenAPI 3.0.x")
    info = doc.get("info")
    fields(info, {"version"}, "info")
    need(all(isinstance(info.get(k), str) and info[k] for k in ("version", "title")), "info", "title and version must be nonempty strings")
    paths = doc.get("paths")
    need(isinstance(paths, dict), "paths", "must be an object")
    result = {}
    for path, operations in paths.items():
        need(re.fullmatch(r"(?:/[A-Za-z0-9._{}-]+)+", path), "paths", f"unsupported path {path!r}")
        templates = re.findall(r"/\{([A-Za-z0-9_-]+)\}(?=/|$)", path)
        need(path.count("{") == path.count("}") == len(templates) == len(set(templates)), path,
             "invalid or repeated template variable")
        fields(operations, METHODS, path)
        for method, op in operations.items():
            if method in DOC:
                continue
            where = f"{method.upper()} {path}"
            fields(op, {"operationId", "parameters", "requestBody", "responses", "tags"}, where)
            params = {}
            parameter_list = op.get("parameters", [])
            need(isinstance(parameter_list, list), where, "parameters must be an array")
            for p in parameter_list:
                fields(p, {"name", "in", "required", "schema"}, where + " parameters")
                name, loc, required = p.get("name"), p.get("in"), p.get("required", False)
                need(isinstance(name, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", name))
                     and loc in ("path", "query") and type(required) is bool, where,
                     "parameter requires a simple name, path/query location, and boolean required")
                need(loc != "path" or (required and name in templates), where, "path parameter must be required and mapped")
                need((loc, name) not in params, where, "duplicate parameter")
                pwhere = f"{where} parameter {loc}:{name}"
                s = p.get("schema")
                schema(s, pwhere)
                need(s["type"] in SCALARS, pwhere, "parameter schemas must be scalar")
                params[loc, name] = (required, s)
            need(set(templates) == {name for loc, name in params if loc == "path"}, where, "missing path parameter")
            request = None
            body = op.get("requestBody")
            if "requestBody" in op:
                fields(body, {"required", "content"}, where + " request")
                req = body.get("required", False)
                need(type(req) is bool, where, "requestBody.required must be boolean")
                request = (req, content(body.get("content"), where + " request"))
            responses = op.get("responses")
            need(isinstance(responses, dict) and responses, where, "nonempty responses object required")
            converted = {}
            for status, response in responses.items():
                need(re.fullmatch(r"[1-5][0-9]{2}", status), where, "expected explicit numeric response status")
                rwhere = f"{where} response {status}"
                fields(response, {"content"}, rwhere)
                need(isinstance(response.get("description"), str), rwhere, "response description required")
                converted[status] = content(response["content"], rwhere) if "content" in response else None
            result[method, path] = (params, request, converted)
    return result

def check_schema(old, new, direction, where, emit):
    if old["type"] != new["type"]:
        emit(where, "TYPE_CHANGED", f"{old['type']} -> {new['type']}")
        return
    t = old["type"]
    if t in SCALARS:
        a, b = old.get("enum"), new.get("enum")
        if direction == "input" and b is not None and (a is None or not set(a) <= set(b)):
            emit(where, "INPUT_ENUM_NARROWED", "a previously valid input may be rejected")
        if direction == "output" and a is not None and (b is None or not set(b) <= set(a)):
            emit(where, "OUTPUT_ENUM_EXPANDED", "an old client may receive an unknown value")
    elif t == "array":
        check_schema(old["items"], new["items"], direction, where + "/items", emit)
    else:
        a, b = old.get("properties", {}), new.get("properties", {})
        ra, rb = set(old.get("required", [])), set(new.get("required", []))
        if direction == "input":
            for p in rb - ra:
                emit(property_path(where, p), "INPUT_REQUIRED_ADDED", "an old request can omit this field")
            for p in set(a) - set(b):
                emit(property_path(where, p), "INPUT_PROPERTY_REMOVED", "an old request can send this field")
        else:
            for p in (ra & set(b)) - rb:
                emit(property_path(where, p), "OUTPUT_REQUIRED_REMOVED", "a required output field is no longer guaranteed")
            for p in set(a) - set(b):
                emit(property_path(where, p), "OUTPUT_PROPERTY_REMOVED", "the documented output field has been removed")
            for p in set(b) - set(a):
                emit(property_path(where, p), "OUTPUT_PROPERTY_ADDED", "old response schema is closed and rejects extra fields")
        for p in a.keys() & b.keys():
            check_schema(a[p], b[p], direction, property_path(where, p), emit)

def compare(old, new):
    changes = []
    def emit(where, kind, detail):
        changes.append(Change(where, kind, detail))
    for (method, path), (p_old, b_old, r_old) in old.items():
        where = f"{method.upper()} {path}"
        key = method, path
        if key not in new:
            emit(where, "OPERATION_REMOVED", "client can no longer call the operation")
            continue
        p_new, b_new, r_new = new[key]
        for (loc, name), (required, sub) in p_new.items():
            pwhere = f"{where} parameter {loc}:{name}"
            prior = p_old.get((loc, name))
            if required and (prior is None or not prior[0]):
                emit(pwhere, "PARAMETER_REQUIRED", "old clients may omit this parameter")
            if prior:
                check_schema(prior[1], sub, "input", pwhere, emit)
        for loc, name in p_old.keys() - p_new.keys():
            emit(f"{where} parameter {loc}:{name}", "PARAMETER_REMOVED", "the documented parameter was removed")
        if b_old is None and b_new and b_new[0]:
            emit(where + " request", "REQUEST_BODY_REQUIRED", "old clients did not send a body")
        elif b_old is not None and b_new is None:
            emit(where + " request", "REQUEST_BODY_REMOVED", "old clients can still send a body")
        elif b_old is not None and b_new is not None:
            if b_new[0] and not b_old[0]:
                emit(where + " request", "REQUEST_BODY_REQUIRED", "old clients could omit the body")
            check_schema(b_old[1], b_new[1], "input", where + " request", emit)
        for status in r_old.keys() - r_new.keys():
            emit(f"{where} response {status}", "RESPONSE_STATUS_REMOVED", "an old documented outcome is gone")
        for status in r_new.keys() - r_old.keys():
            emit(f"{where} response {status}", "RESPONSE_STATUS_ADDED", "old clients may not recognize the outcome")
        for status in r_old.keys() & r_new.keys():
            a, b = r_old[status], r_new[status]
            rwhere = f"{where} response {status}"
            if (a is None) != (b is None):
                emit(rwhere, "RESPONSE_BODY_CHANGED", "response body presence changed")
            elif a is not None and b is not None:
                check_schema(a, b, "output", rwhere, emit)
    return sorted(changes)

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON field: {key!r}")
        result[key] = value
    return result

def no_constant(value):
    raise InputError(f"illegal JSON constant {value}")

def load(path):
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
        need(len(raw) <= MAX_BYTES, str(path), "document exceeds 1 MiB")
        return read_contract(json.loads(raw.decode(), object_pairs_hook=unique_object, parse_constant=no_constant))
    except (OSError, RecursionError, ValueError) as exc:
        raise InputError(f"{path}: {exc}") from exc

def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("old", type=Path)
    cli.add_argument("new", type=Path)
    cli.add_argument("--format", choices=("text", "json"), default="text")
    args = cli.parse_args(argv)
    try:
        changes = compare(load(args.old), load(args.new))
    except InputError as exc:
        if args.format == "json":
            print(json.dumps({"status": "input_error", "error": str(exc)}, ensure_ascii=True))
        else:
            print("Input error:", str(exc), file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps({"status": "breaking" if changes else "compatible",
                          "changes": [asdict(c) for c in changes]}, ensure_ascii=True, indent=2))
    elif not changes:
        print("Compatible in the supported profile: no breaking changes detected.")
    else:
        for change in changes:
            print(f"BREAK {change.kind}: {change.location}: {change.detail}")
        print(f"{len(changes)} breaking change(s).")
    return int(bool(changes))

if __name__ == "__main__":
    raise SystemExit(main())
