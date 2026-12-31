"""Resolve OOXML formatting properties without mutating the package."""

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS = {"w": W, "a": A}


def tag(name):
    return f"{{{W}}}{name}"


def val(node, attr="val"):
    return None if node is None else node.get(tag(attr))


class Styles:
    def __init__(self, root, theme=None):
        self.styles = {val(s, "styleId"): s for s in root.findall("w:style", NS)}
        self.default = {val(s, "type"): key for key, s in self.styles.items()
                        if val(s, "default") in ("1", "true", "on")}
        self.defaults = root.find("w:docDefaults", NS)
        self.theme = theme

    def chain(self, key):
        seen = set()
        while key in self.styles and key not in seen:
            seen.add(key)
            style = self.styles[key]
            yield style
            key = val(style.find("w:basedOn", NS))

    def style_id(self, p):
        return val(p.find("w:pPr/w:pStyle", NS)) or self.default.get("paragraph")

    def style_name(self, p):
        style = self.styles.get(self.style_id(p))
        return val(style.find("w:name", NS)) if style is not None else None

    def layers(self, p, run=None):
        ppr = p.find("w:pPr", NS)
        chain = list(self.chain(self.style_id(p)))
        if run is None:
            yield ppr
            for s in chain:
                yield s.find("w:pPr", NS)
            if self.defaults is not None:
                yield self.defaults.find("w:pPrDefault/w:pPr", NS)
        else:
            rpr = run.find("w:rPr", NS)
            yield rpr
            character = val(run.find("w:rPr/w:rStyle", NS))
            for s in self.chain(character or self.default.get("character")):
                yield s.find("w:rPr", NS)
            for s in chain:
                yield s.find("w:rPr", NS)
            if self.defaults is not None:
                yield self.defaults.find("w:rPrDefault/w:rPr", NS)

    def property(self, p, name, attr="val", run=None):
        for layer in self.layers(p, run):
            if layer is not None:
                value = val(layer.find(f"w:{name}", NS), attr)
                if value is not None:
                    return value
        return None

    def font(self, p, run, script):
        theme_key = {"ascii": "asciiTheme", "hAnsi": "hAnsiTheme", "eastAsia": "eastAsiaTheme", "cs": "cstheme"}[script]
        for layer in self.layers(p, run):
            if layer is None:
                continue
            fonts = layer.find("w:rFonts", NS)
            theme = val(fonts, theme_key)
            if theme:
                return self.theme_font(theme)
            explicit = val(fonts, script)
            if explicit:
                return explicit
        return None

    def theme_font(self, key):
        if self.theme is None:
            return None
        family = "majorFont" if key.startswith("major") else "minorFont" if key.startswith("minor") else None
        script = "ea" if key.endswith("EastAsia") else "cs" if key.endswith("Bidi") else "latin"
        if family is None:
            return None
        item = self.theme.find(f".//a:fontScheme/a:{family}/a:{script}", NS)
        return item.get("typeface") or None if item is not None else None

    def paragraph_format(self, p):
        line = self.property(p, "spacing", "line")
        line_rule = self.property(p, "spacing", "lineRule") or "auto"
        first = 0.0
        for layer in self.layers(p):
            if layer is None:
                continue
            ind = layer.find("w:ind", NS)
            if val(ind, "firstLineChars") is not None or val(ind, "hangingChars") is not None:
                first = None
                break
            if val(ind, "hanging") is not None:
                first = -int(val(ind, "hanging")) / 20
                break
            if val(ind, "firstLine") is not None:
                first = int(val(ind, "firstLine")) / 20
                break
        before = self.property(p, "spacing", "before") or "0"
        after = self.property(p, "spacing", "after") or "0"
        if self.property(p, "spacing", "beforeAutospacing") in ("1", "true", "on") or self.property(p, "spacing", "beforeLines") is not None:
            before = None
        if self.property(p, "spacing", "afterAutospacing") in ("1", "true", "on") or self.property(p, "spacing", "afterLines") is not None:
            after = None
        return {
            "line_spacing": (int(line) / 240 if line_rule == "auto" else f"{int(line)/20:g} pt ({line_rule})") if line else None,
            "space_before_pt": int(before) / 20 if before is not None else None,
            "space_after_pt": int(after) / 20 if after is not None else None,
            "first_line_indent_pt": first,
            "alignment": self.property(p, "jc") or "left",
        }

    def run_format(self, p, r):
        size = self.property(p, "sz", run=r)
        cs_size = self.property(p, "szCs", run=r)
        return {"font_size_pt": int(size)/2 if size else None,
                "complex_font_size_pt": int(cs_size)/2 if cs_size else None,
                "font_name": self.font(p, r, "ascii"),
                "hansi_font": self.font(p, r, "hAnsi"),
                "east_asia_font": self.font(p, r, "eastAsia"),
                "complex_font": self.font(p, r, "cs")}

    def heading_level(self, p):
        outline = self.property(p, "outlineLvl")
        if outline is not None:
            level = int(outline)
            return level + 1 if 0 <= level <= 8 else None
        import re
        name = self.style_name(p) or ""
        match = re.fullmatch(r"(?:heading\s*|标题\s*)([1-9])", name, re.IGNORECASE)
        return int(match.group(1)) if match else None

