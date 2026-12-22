"""Formulas pinned by the golden regression test, grouped as in architecture doc section 9.2."""

from __future__ import annotations

FORMULAS: dict[str, str] = {
    # Fractions
    "frac_simple": r"\frac{a+b}{c-d}",
    "frac_nested": r"\frac{1}{1+\frac{1}{1+\frac{1}{x}}}",
    "frac_unbraced": r"\frac12 + \dfrac{x}{3} - \tfrac{y}{4}",
    "quadratic_roots": r"x_{1,2} = \frac{-b \pm \sqrt{b^2-4ac}}{2a}",
    # Radicals
    "sqrt_simple": r"\sqrt{x^2+y^2}",
    "sqrt_degree": r"\sqrt[3]{1+\frac{x}{2}}",
    "sqrt_nested": r"\sqrt{2+\sqrt{2+\sqrt{2}}}",
    # Scripts and primes
    "mass_energy": r"E = mc^2",
    "scripts_both": r"a_{i,j}^{(k)} + x_n^{2^m}",
    "primes": r"f''(x) + f'(x)^2 = 0",
    "isotope": r"{}_{92}^{238}U",
    "chemistry": r"Al_2(SO_4)_3",
    "degrees": r"\theta = 90^\circ",
    # Large operators
    "sum_limits": r"\sum_{i=1}^{n} i^2 = \frac{n(n+1)(2n+1)}{6}",
    "sum_nolimits": r"\sum\nolimits_{i=1}^{n} a_i",
    "prod_limits": r"\prod_{k=1}^{m} (1+x_k)",
    "integral_gauss": r"\int_{0}^{\infty} e^{-x^2} dx = \frac{\sqrt{\pi}}{2}",
    "integral_limits": r"\int\limits_{a}^{b} f(x)\,dx = F(b)-F(a)",
    "integral_double": r"\iint_{D} f(x,y)\,dx\,dy",
    "integral_contour": r"\oint_{C} P\,dx + Q\,dy",
    "limit": r"\lim_{x \to 0} \frac{\sin x}{x} = 1",
    "max_min": r"\max_{x \in A} f(x) \ge \min_{x \in A} f(x)",
    # Delimiters
    "delim_stretch": r"\left(\frac{x+1}{x-1}\right)^2",
    "delim_brackets": r"\left[ \frac{a}{b} \right] + \left\{ \frac{c}{d} \right\}",
    "delim_eval": r"\left. \frac{x^2}{2} \right|_{0}^{1}",
    "delim_norm": r"\left\| x \right\| + |y| + \|z\|",
    "delim_angle": r"\left\langle u, v \right\rangle = \langle v, u \rangle",
    "delim_big": r"\Bigg( \bigg( \Big( \big( ( x ) \big) \Big) \bigg) \Bigg)",
    # Accents and braces
    "accents": r"\hat{a} + \bar{b} + \vec{c} + \tilde{d} + \dot{e} + \ddot{x}",
    "over_under_line": r"\overline{A+B} = \underline{CD}",
    "overbrace": r"\overbrace{a+a+a}^{n} + \underbrace{b+b}_{m}",
    # Environments
    "matrix_plain": r"\begin{matrix} 1 & 2 \\ 3 & 4 \end{matrix}",
    "matrix_paren": r"\begin{pmatrix} \cos t & -\sin t \\ \sin t & \cos t \end{pmatrix}",
    "matrix_bracket": r"\begin{bmatrix} 1 & 0 & 0 \\ 0 & 1 & 0 \\ 0 & 0 & 1 \end{bmatrix}",
    "matrix_det": r"\begin{vmatrix} a & b \\ c & d \end{vmatrix} = ad-bc",
    "cases": r"|x| = \begin{cases} x, & x \geq 0 \\ -x, & x < 0 \end{cases}",
    "aligned": r"\begin{aligned} y &= (x+1)^2 \\ &= x^2+2x+1 \end{aligned}",
    "array_columns": r"\begin{array}{l|cr} a & 1 & 100 \\ \hline abc & 22 & 5 \end{array}",
    # Relations, sets and arrows
    "relations": r"a \ne b \le c \ge d \approx e \sim f",
    "relations_strong": r"a \equiv b \ll c \gg d \propto e",
    "sets": r"x \in A \cup B,\ y \notin A \cap B,\ A \subset B \subseteq C",
    "arrows": r"p \to q \Rightarrow r \Leftrightarrow s",
    "binary_ops": r"a \times b \div c \cdot d \pm e \mp f",
    # Symbols, functions, text and spacing
    "greek_lower": r"\alpha + \beta + \gamma + \delta + \lambda + \mu + \omega",
    "greek_upper": r"\Delta + \Sigma + \Pi + \Omega",
    "calculus_symbols": r"\nabla \cdot F = \frac{\partial F}{\partial x}, \hbar",
    "functions": r"\sin^2 x + \cos^2 x = \ln e + \log_2 2 - 1",
    "text_units": r"\text{公式} = \frac{s}{t}\ \mathrm{m/s}",
    "spacing": r"a\,b\:c\;d\quad e\qquad f\!g",
}
