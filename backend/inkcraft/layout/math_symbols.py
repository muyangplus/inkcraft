"""Symbol, operator, function, accent, and style metric tables for math typesetting."""

from __future__ import annotations

from typing import Literal

MathStyle = Literal["D", "T", "S", "SS"]
AtomKind = Literal["ord", "op", "bin", "rel", "open", "close", "punct", "inner"]

STYLE_SCALE: dict[MathStyle, float] = {"D": 1.0, "T": 1.0, "S": 0.64, "SS": 0.46}

GREEK_AND_SYMBOLS: dict[str, tuple[str, AtomKind, bool]] = {
    r"\alpha": ("α", "ord", True),
    r"\beta": ("β", "ord", True),
    r"\gamma": ("γ", "ord", True),
    r"\delta": ("δ", "ord", True),
    r"\epsilon": ("ε", "ord", True),
    r"\varepsilon": ("ε", "ord", True),
    r"\zeta": ("ζ", "ord", True),
    r"\eta": ("η", "ord", True),
    r"\theta": ("θ", "ord", True),
    r"\vartheta": ("θ", "ord", True),
    r"\iota": ("ι", "ord", True),
    r"\kappa": ("κ", "ord", True),
    r"\lambda": ("λ", "ord", True),
    r"\mu": ("μ", "ord", True),
    r"\nu": ("ν", "ord", True),
    r"\xi": ("ξ", "ord", True),
    r"\pi": ("π", "ord", True),
    r"\varpi": ("π", "ord", True),
    r"\rho": ("ρ", "ord", True),
    r"\sigma": ("σ", "ord", True),
    r"\tau": ("τ", "ord", True),
    r"\upsilon": ("υ", "ord", True),
    r"\phi": ("φ", "ord", True),
    r"\varphi": ("φ", "ord", True),
    r"\chi": ("χ", "ord", True),
    r"\psi": ("ψ", "ord", True),
    r"\omega": ("ω", "ord", True),
    r"\Gamma": ("Γ", "ord", False),
    r"\Delta": ("Δ", "ord", False),
    r"\Theta": ("Θ", "ord", False),
    r"\Lambda": ("Λ", "ord", False),
    r"\Xi": ("Ξ", "ord", False),
    r"\Pi": ("Π", "ord", False),
    r"\Sigma": ("Σ", "ord", False),
    r"\Phi": ("Φ", "ord", False),
    r"\Psi": ("Ψ", "ord", False),
    r"\Omega": ("Ω", "ord", False),
    r"\infty": ("∞", "ord", False),
    r"\partial": ("∂", "ord", False),
    r"\nabla": ("∇", "ord", False),
    r"\hbar": ("ℏ", "ord", True),
    r"\varsigma": ("ς", "ord", True),
    r"\Upsilon": ("Υ", "ord", False),
    r"\pm": ("±", "bin", False),
    r"\mp": ("∓", "bin", False),
    r"\times": ("×", "bin", False),
    r"\div": ("÷", "bin", False),
    r"\cdot": ("·", "bin", False),
    r"\ast": ("*", "bin", False),
    r"\star": ("*", "bin", False),
    r"\leq": ("≤", "rel", False),
    r"\le": ("≤", "rel", False),
    r"\geq": ("≥", "rel", False),
    r"\ge": ("≥", "rel", False),
    r"\neq": ("≠", "rel", False),
    r"\ne": ("≠", "rel", False),
    r"\approx": ("≈", "rel", False),
    r"\equiv": ("≡", "rel", False),
    r"\sim": ("~", "rel", False),
    r"\propto": ("∝", "rel", False),
    r"\ll": ("≪", "rel", False),
    r"\gg": ("≫", "rel", False),
    r"\in": ("∈", "rel", False),
    r"\notin": ("∉", "rel", False),
    r"\subset": ("⊂", "rel", False),
    r"\subseteq": ("⊆", "rel", False),
    r"\supset": ("⊃", "rel", False),
    r"\supseteq": ("⊇", "rel", False),
    r"\cup": ("∪", "bin", False),
    r"\cap": ("∩", "bin", False),
    r"\to": ("→", "rel", False),
    r"\rightarrow": ("→", "rel", False),
    r"\longrightarrow": ("→", "rel", False),
    r"\leftarrow": ("←", "rel", False),
    r"\gets": ("←", "rel", False),
    r"\leftrightarrow": ("↔", "rel", False),
    r"\Rightarrow": ("⇒", "rel", False),
    r"\implies": ("⇒", "rel", False),
    r"\Leftrightarrow": ("⇔", "rel", False),
    r"\iff": ("⇔", "rel", False),
    r"\degree": ("°", "ord", False),
    r"\circ": ("°", "bin", False),
    r"\ldots": ("…", "ord", False),
    r"\cdots": ("…", "ord", False),
    r"\dots": ("…", "ord", False),
    r"\{": ("{", "open", False),
    r"\}": ("}", "close", False),
    r"\%": ("%", "ord", False),
    r"\_": ("_", "ord", False),
    r"\&": ("&", "ord", False),
    r"\#": ("#", "ord", False),
    r"\$": ("$", "ord", False),
}

FUNC_COMMANDS = frozenset(
    {
        r"\sin",
        r"\cos",
        r"\tan",
        r"\cot",
        r"\sec",
        r"\csc",
        r"\arcsin",
        r"\arccos",
        r"\arctan",
        r"\sinh",
        r"\cosh",
        r"\tanh",
        r"\log",
        r"\ln",
        r"\exp",
        r"\arg",
    }
)

# Upright operator names whose limits stack above/below in display style.
LIMIT_FUNC_COMMANDS = frozenset(
    {r"\lim", r"\max", r"\min", r"\sup", r"\inf", r"\det", r"\gcd", r"\Pr"}
)
INTEGRAL_COMMANDS = frozenset({r"\int", r"\iint", r"\oint"})
BIG_OP_COMMANDS = (
    frozenset({r"\sum", r"\prod", r"\bigcup", r"\bigcap"}) | INTEGRAL_COMMANDS | LIMIT_FUNC_COMMANDS
)
BRACE_COMMANDS = frozenset({r"\overbrace", r"\underbrace"})
# Delimiter commands usable without \left/\right -> (canonical delimiter, atom kind)
DELIMITER_COMMANDS: dict[str, tuple[str, AtomKind]] = {
    r"\langle": ("⟨", "open"),
    r"\rangle": ("⟩", "close"),
    r"\lfloor": ("⌊", "open"),
    r"\rfloor": ("⌋", "close"),
    r"\lceil": ("⌈", "open"),
    r"\rceil": ("⌉", "close"),
    r"\lvert": ("|", "open"),
    r"\rvert": ("|", "close"),
    r"\vert": ("|", "ord"),
    r"\lVert": ("‖", "open"),
    r"\rVert": ("‖", "close"),
    r"\Vert": ("‖", "ord"),
    r"\|": ("‖", "ord"),
}
# \big family -> total delimiter height in em (TeX sizes)
DELIMITER_SIZES: dict[str, float] = {
    prefix + suffix: size
    for prefix, size in ((r"\big", 1.2), (r"\Big", 1.8), (r"\bigg", 2.4), (r"\Bigg", 3.0))
    for suffix in ("", "l", "r", "m")
}
ACCENT_COMMANDS = frozenset(
    {r"\overline", r"\underline", r"\hat", r"\bar", r"\vec", r"\tilde", r"\dot", r"\ddot"}
)
SPACE_COMMANDS: dict[str, float] = {
    r"\,": 3.0 / 18.0,
    r"\:": 4.0 / 18.0,
    r"\;": 5.0 / 18.0,
    r"\ ": 5.0 / 18.0,
    r"\quad": 1.0,
    r"\qquad": 2.0,
    r"\!": -3.0 / 18.0,
}
IGNORED_SIZING_CMDS = frozenset(
    {
        r"\middle",
        r"\hline",
        r"\limits",
        r"\nolimits",
        r"\displaystyle",
        r"\textstyle",
        r"\cal",
        r"\rm",
        r"\bf",
        r"\it",
        r"\tiny",
        r"\small",
        r"\footnotesize",
        r"\normalsize",
        r"\large",
        r"\Large",
    }
)
RAW_TEXT_COMMANDS = frozenset(
    {r"\text", r"\textbf", r"\textit", r"\mathrm", r"\mathbf", r"\operatorname", r"\operatorname*", r"\mbox", r"\begin", r"\end"}
)
