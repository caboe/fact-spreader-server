# Design reference renders

These six PNG files are the v1.0 reference renders supplied with
[`docs/Fact-Spreader_Design-Requirements.md`](../../Fact-Spreader_Design-Requirements.md).
They are the visual target for the responsive layout in §2 of the requirements; the
implementation is checked against them, not the other way round. The filenames keep the
names of the supplied package ("Handy" = phone, "Grossbildschirm" = large screen).

| File | Viewport width | Image size |
| --- | ---: | ---: |
| `Responsive_01_Handy_375px.png` | 375 px | 375 × 2730 |
| `Responsive_02_Tablet_768px.png` | 768 px | 768 × 2806 |
| `Responsive_03_Desktop_1440px.png` | 1440 px | 1440 × 1945 |
| `Responsive_04_Grossbildschirm_2560px.png` | 2560 px | 2560 × 1572 |
| `Responsive_05_4K_3840px.png` | 3840 px | 3840 × 2164 |
| `Responsive_06_Ultrawide_11600px.png` | 11600 px | 11600 × 2164 |

The logo mark the application uses is
`web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg` (Check, RGB deep; it replaced
Concept 07 — Evidence Network on 2026-12-12, D152). The SVG is the authoritative vector
source; its original colors are preserved: gray `#626D74`, red `#A91F35`, green
`#087443` and blue `#173F8A`.

## Not evidence of the running app

These files are design reference material. They were supplied with the requirements and
were not captured from this implementation. They do not prove that the running application
meets the requirements, and they must not be cited as acceptance evidence.

Evidence of the running app — the commands that ran, the captures at the required widths
and the known limitations — lives in
[`docs/DESIGN_REPORT.md`](../../DESIGN_REPORT.md).
