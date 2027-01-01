# Fact Spreader – Design Requirements

**Scope:** Editorial Queue and shared application elements  
**Design direction:** Magazine composition, light theme, deep blue and blue-gray  
**Version:** 1.0, December 12, 2026  
**Technical foundation:** Semantic HTML, mobile-first CSS, local JavaScript interactions

## 1. Purpose and Design Principles

The interface combines a calm editorial appearance with an efficient review workspace. Content, sources, and review actions take priority over decorative effects.

The following principles are mandatory:

- **Mobile first:** The base layout is single-column. Larger layouts are added progressively through media queries.
- **Editorial hierarchy:** Sans-serif interface elements are paired with an editorial serif for headings and document titles.
- **Contained workspace:** On large and extremely wide displays, the workspace remains centered and readable instead of stretching indefinitely.
- **Quiet color surfaces:** Deep blue serves as the interaction and selection accent. Blue-gray structures surfaces and borders. Burgundy is reserved for warnings and deletion actions.
- **No overflow compromises:** No horizontal page scrolling, clipped URLs, or excessively stretched form elements.
- **Usability before aesthetics:** Every visible control requires a real action, a focus state, and an adequate target size.

## 2. Resolutions, Breakpoints, and Page Width

### 2.1 Required Test Widths

The layout must be tested at least at the following viewport widths:

| Device class | Width | Expected behavior |
|---|---:|---|
| Phone | 375 px | Single column, mobile navigation, collapsible filters |
| Tablet | 768 px | Filters visible, document list and detail view in two columns |
| Small desktop | 1024 px | Twelve-column page grid, left context rail, review content stacked |
| Desktop | 1440 px | Document list and detail view side by side |
| Large screen | 2560 px | Centered workspace with a bounded width |
| 4K | 3840 px | Same reading dimensions as large screens, no stretched content |
| Ultra-wide screen | 11600 px | Centered workspace, no horizontal overflow |

Intermediate sizes around **640, 768, 1024, 1280, and 1600 px** must also be checked.

### 2.2 Maximum Content Width

- Default: `--page-max: 1920px`.
- From **1600 px**: `--page-max: 2240px`.
- The header and page content use the same maximum width and are centered horizontally.
- **Update 2026-12-12:** ordinary page content fills the centered content column; page-level
  width caps were removed so headings, forms and panels align to the column. Auth cards and
  long-form prose keep their own narrower measure (D154).
- The background remains visible outside the workspace. Text lines, cards, and controls must not stretch to the full physical display width.

### 2.3 Responsive Stages

| Breakpoint | Layout requirements |
|---|---|
| **Base, below 640 px** | Single column; 16 px page gutters; two-column statistics with the fifth value spanning the full width; navigation and filters controlled by toggles; single-column review area. |
| **40 rem / 640 px** | 24 px page gutters; five-column statistics; two-column filter fields; two-column detail actions; three-part quality row. |
| **48 rem / 768 px** | Filters permanently visible in three columns; review grid `0.86fr / 1.14fr`; two-column document cards; detail actions return to one column. |
| **64 rem / 1024 px** | Full desktop navigation; twelve-column page grid; filters on the left; review area initially single-column. |
| **80 rem / 1280 px** | Two-column review grid: `minmax(270px, 0.78fr)` and `minmax(0, 1.35fr)`; increased page spacing. |
| **100 rem / 1600 px** | Maximum page width of 2240 px; review grid `minmax(330px, 0.8fr)` and `minmax(0, 1.4fr)`; more generous detail spacing. |

### 2.4 Desktop Grid from 1024 px

The page grid consists of **twelve flexible columns** using `minmax(0, 1fr)`:

| Element | Grid position |
|---|---|
| Editorial introduction | Columns 1–3, row 1 |
| Statistics | Columns 4–12, row 1 |
| View tabs | Columns 1–3, row 2 |
| Indexing progress | Columns 4–12, row 2 |
| Search and filters | Columns 1–3, row 3 |
| Review workspace | Columns 4–12, row 3 |

To prevent large viewport heights from creating unnatural gaps, the following applies from 1024 px:

```css
grid-auto-rows: max-content;
align-content: start;
```

The filters and review area occupy the same grid row. The filter panel uses `align-self: start` so it is not stretched to the height of the detail view.

## 3. Spacing and Dimensions

### 3.1 Page and Header

| Element | Requirement |
|---|---|
| Mobile header | Minimum height 68 px, padding 10 px 16 px |
| Desktop header | Minimum height 72 px, horizontal padding 24 px; 32 px from 1280 px |
| Mobile page container | Padding 28 px 16 px 48 px |
| Tablet page container | Top padding 36 px, horizontal padding 24 px, gap 32 px |
| Desktop page container | Column gap 24 px, row gap 30 px |
| Page container from 1280 px | Padding 40 px 32 px 56 px, column gap 32 px |
| Default mobile grid gap | 28 px |
| Review grid gap | 24 px |
| Space below the page's main heading (`h1`) | 24 px (`--page-title-gap`) on every page (added 2026-12-27 at the human's request, D171) |

### 3.2 Component Spacing

- Filter panel: **20 px padding**, **18 px gap** between groups.
- Filter field groups: **14 px gap**; legend with **12 px bottom margin**.
- Document list: **10 px gap** between cards.
- Document card: **16 px 12 px padding**, **9 px column gap**.
- Detail panel: **22 px 18 px** on mobile, **24–34 px** on larger layouts.
- Duplicate notice: **18 px padding**, **22 px top margin**.
- Metadata rows: **11 px vertical padding**, **12 px column gap**.
- Dialog: **24 px padding**; **18 px content spacing**, **24 px action spacing**.
- Buttons and interactive controls: generally at least **44 px high**.

Spacing should primarily follow a 4/8 px rhythm. Deviating values in this specification are optical corrections and must not be changed arbitrarily.

## 4. Colors

### 4.1 Color System

Colors are maintained in three tiers:

1. **Primitive palette:** Immutable base colors.
2. **Semantic tokens:** Meaning such as surface, text, accent, border, or danger.
3. **Components:** Use semantic tokens exclusively.

The OKLCH values are the authoritative source. Hex values are provided as references for the core brand colors.

### 4.2 Primitive Palette

| Token | OKLCH | Reference / usage |
|---|---|---|
| `--p-blue-900` | `oklch(0.29 0.066 255)` | Dark hover and active tone |
| `--p-blue-700` | `oklch(0.42 0.098 255)` | Deep blue, target reference `#004B82` |
| `--p-blue-600` | `oklch(0.49 0.108 255)` | Focus and lighter blue accent |
| `--p-blue-gray-500` | `oklch(0.72 0.018 225)` | Blue-gray, target reference `#A4B1B3` |
| `--p-blue-gray-300` | `oklch(0.86 0.012 225)` | Borders and progress-track background |
| `--p-blue-gray-150` | `oklch(0.93 0.008 225)` | Outer workspace surface |
| `--p-blue-gray-075` | `oklch(0.968 0.006 225)` | Inner page surface |
| `--p-blue-gray-050` | `oklch(0.982 0.004 225)` | Raised card and panel surface |
| `--p-ink` | `oklch(0.255 0.025 250)` | Primary text and toast surface |
| `--p-burgundy` | `oklch(0.39 0.095 15)` | Burgundy, target reference `#6F2C30` |
| `--p-rose` | `oklch(0.91 0.035 20)` | Warning background, target reference `#E9D1C7` |

### 4.3 Semantic Tokens

| Semantic token | Value |
|---|---|
| `--canvas` | `var(--p-blue-gray-150)` |
| `--surface` | `var(--p-blue-gray-075)` |
| `--surface-raised` | `var(--p-blue-gray-050)` |
| `--surface-selected` | `oklch(0.915 0.018 235)` |
| `--text` | `var(--p-ink)` |
| `--text-secondary` | `oklch(0.43 0.02 245)` |
| `--accent` | `var(--p-blue-700)` |
| `--accent-hover` | `var(--p-blue-900)` |
| `--border` | `var(--p-blue-gray-300)` |
| `--danger` | `var(--p-burgundy)` |
| `--danger-soft` | `var(--p-rose)` |
| `--focus` | `var(--p-blue-600)` |

Additional defined colors:

- Header: `oklch(0.975 0.005 225 / 0.96)`.
- Panel shadow: `0 10px 28px oklch(0.3 0.025 250 / 0.055)`.
- Dialog backdrop: `oklch(0.18 0.02 250 / 0.46)` with `blur(3px)`.
- Counters on action buttons: `oklch(1 0 0 / 0.15)` as a subtle surface.
- Approved status: text `oklch(0.36 0.09 155)`, background `oklch(0.93 0.035 155)`.

### 4.4 Color Rules

- Do not use pure black or pure white for large standard surfaces; use tinted blue-gray and ink values.
- Use deep blue sparingly for primary actions, selection, focus, and progress.
- Do not use burgundy as a general brand accent. Reserve it for warnings, duplicate deletion, and destructive actions.
- Use secondary text only on quiet, light surfaces; never place gray text on strong color surfaces.
- Contrast: at least **4.5:1 for body text** and **3:1 for large text and UI components**.

## 5. Typography

### 5.1 Font Families

```css
--font-ui: "Noto Sans", "Segoe UI", sans-serif;
--font-display: "Noto Serif Display", Georgia, serif;
--font-brand: "DejaVu Serif", Georgia, serif;
```

- **UI font:** Navigation, forms, buttons, metadata, notices, and general body text.
- **Editorial font:** Page title, statistics, document titles, detail title, and dialog headings.
- **Brand font:** the header wordmark uses DejaVu Serif Bold (self-hosted; added
  2026-12-12 at the human's request, D153).
- The font stacks work without external font services. Local system fonts are acceptable fallbacks.

### 5.2 Font Sizes and Styles

| Element | Requirement |
|---|---|
| Body text | 16 px, line-height 1.6, regular |
| Brand name | DejaVu Serif Bold, 22 px, weight 700, letter spacing `-0.02em`; 24 px from 1024 px (size raised 2026-12-12 D151, font D153) |
| Mobile page title | `clamp(50px, 15vw, 76px)`, weight 400, line-height 0.94 |
| Page title from 768 px | 76 px |
| Page title from 1024 px | `clamp(64px, 6.2vw, 96px)` |
| General page title | Maximum width 10 characters, letter spacing `-0.055em`, `font-variation-settings: "wdth" 75` |
| Statistics values | 48 px; 56 px from 640 px; weight 400, line-height 1 |
| Statistics and section labels | 12 px, weight 700, letter spacing `0.095em`, uppercase |
| Document title | 19 px, weight 600, line-height 1.25; 18 px from 768 px; 20 px from 1600 px |
| Detail title | `clamp(27px, 7vw, 38px)`, weight 500, line-height 1.12, letter spacing `-0.025em` |
| Dialog title | 30 px, line-height 1.2 |
| Metadata | Terms 13 px, values 14 px |
| Helper and status information | 13–14 px |
| Primary and danger buttons | Weight 650; secondary buttons weight 600 |

### 5.3 Text Behavior

- Introductory text: maximum width **35 characters**, **20 px top margin**.
- Longer editorial text should not exceed a reading width of approximately **65–75 characters**.
- Document titles, detail titles, and URLs use `overflow-wrap: anywhere`.
- Statistics numbers use `lining-nums`; dynamic counters use `tabular-nums` where appropriate.
- Text must never become unreadable due to clipped containers or fixed heights.

## 6. Logo and Brand Appearance

The selected logo mark is **Check, RGB deep (Haken, RGB Tief)**. It is a subdued gray
check mark with three colored source dots: red at the left end, green at the bend and blue
at the right end. It replaced Concept 07 – Evidence Network on 2026-12-12 at the human's
request (D152).

Integration requirements:

- `Fact-Spreader_Logo_RGB-Haken.svg` is the authoritative vector source.
- The logo mark appears alongside the existing “Fact Spreader” wordmark text.
- Header size: **34 × 34 px on mobile**, **42 × 42 px from tablet**; **10 px gap** to the
  wordmark text. (The original recommendation was 28 × 28 / 32 × 32 px; it was raised at
  the human's request on 2026-12-12, D151. Proportions, clear space and colors are
  unchanged.)
- Always preserve proportions; do not stretch, rotate, or add shadows.
- Minimum clear space around the logo: one quarter of the symbol width.
- Preserve the original colors: gray `#626D74`, red `#A91F35`, green `#087443`, and blue `#173F8A`.
- The SVG contains vector shapes only, with no embedded raster image or text screenshot.


## 7. Components

### 7.1 Header and Navigation

- Header: `position: sticky`, `top: 0`, semantic layer `z-index: 20`.
- Slightly transparent background with `backdrop-filter: blur(12px)` and a 1 px bottom border.
- Mobile navigation: hidden by default and accessible through a menu toggle; items stack vertically when open.
- Desktop navigation: horizontal, wrapping flex row aligned to the right.
- Navigation buttons: at least 44 px high on mobile and 46 px on desktop.
- Active navigation item: deep blue, weight 700; on desktop, an additional 2 px underline.
- User and menu controls: minimum target size of 44 × 44 px.

### 7.2 Statistics and Progress

- Statistics with 1 px top and bottom rules; internal dividers in blue-gray.
- Two columns on mobile, with the fifth value spanning the full width. Five equally flexible columns from 640 px.
- Progress bar: 5 px high, 4 px radius, `--p-blue-gray-300` track, and `--accent` fill.
- Progress label and percentage appear in the same flex row.

### 7.3 Tabs, Search, and Filters

- Tabs: minimum height 44 px, padding 9 px 15 px, radius 24 px, and a 1 px border.
- Active tab: `--surface-selected`, with text and border in `--accent`.
- Filter panel: radius 10 px, 1 px border, and `--surface-raised`.
- From 1024 px, the filter panel loses its padding, border, radius, and separate background surface; it becomes part of the left context rail.
- Search field: minimum height 46 px, with an internal input at least 44 px high and a radius of 5 px.
- Select fields: minimum height 44 px, padding 8 px 34 px 8 px 11 px.
- Search button: full filter width, minimum height 44 px.
- Mobile filters require a visible toggle with an updated `aria-expanded` state.

### 7.4 Document List

- List heading at least 58 px high, with the result count aligned to the right.
- Card: radius 3 px, 1 px border, and a transparent 3 px left border.
- Default grid: `28px minmax(0, 1fr) 24px`; the quality badge may be hidden at intermediate widths.
- Selected card: `--surface-selected`, left border in `--accent`, and remaining borders in `--p-blue-gray-500`.
- Selection checkbox: 18 × 18 px, within an interactive target at least 44 px high.
- Empty state: 24 px padding, dashed border, and clear status text.

### 7.5 Detail Panel and Metadata

- Panel: radius 10 px, 1 px border, `--surface-raised`, and a subtle panel shadow.
- Status badge: radius 4 px, small uppercase text, and `0.06em` letter spacing.
- Duplicate section: its own quiet surface with a 1 px border and 5 px radius; no additional nested cards outside this functional notice.
- Metadata grid: `minmax(96px, 0.38fr) minmax(0, 1fr)` with horizontal dividers.
- License selection and page selection: minimum height 44 px.
- Action buttons: full available width; counts displayed as subtle rounded badges.

### 7.6 Buttons and Form States

- Primary button: background and border `--accent`, text `--surface-raised`; hover `--accent-hover`.
- Secondary button: `--surface-raised`, text `--accent`, border `--border`; hover `--surface-selected`.
- Danger button: background `--danger`; hover `oklch(0.32 0.08 15)`.
- Outlined danger button: transparent background, text and border `--danger`; hover `--danger-soft`.
- Disabled controls: opacity 0.48 and `cursor: not-allowed`.
- Pressed buttons: brief, subtle scaling to 0.97–0.98; no pronounced motion effect.

### 7.7 Dialog and Toast

- Dialog width: `min(620px, calc(100% - 32px))`.
- Maximum dialog height: `min(80dvh, 760px)` with internal scrolling.
- Native `<dialog>` with a title, close control, Escape support, and visible focus.
- Toast: horizontally centered, positioned `max(20px, env(safe-area-inset-bottom))` from the bottom, with a maximum width of `calc(100% - 32px)`.
- Toast messages are announced through a live region and do not block interaction.

## 8. Borders, Radii, Shadows, and Motion

| Property | Requirement |
|---|---|
| Small radius | `--radius-small: 5px` |
| Panel radius | `--radius-panel: 10px` |
| Standard border | 1 px in `--border` |
| Left selection accent | 3 px in `--accent` |
| Panel shadow | `0 10px 28px oklch(0.3 0.025 250 / 0.055)` |
| Focus | 2 px outer outline in `--focus`, with 3 px offset |
| Standard transitions | 150–160 ms, preferably `ease-out` |
| Toast transition | 180 ms for opacity and transform |
| Motion scope | Transform and opacity only; no layout animations |

With `prefers-reduced-motion: reduce`, animations and transitions are disabled and smooth scrolling is turned off. Content must never become visible or operable only after an animation.

## 9. Interaction and Accessibility

- Every visible button, link, and form must have a comprehensible effect; no placeholder actions.
- `:focus-visible` must be clearly visible on every interactive component.
- Touch targets must be at least **44 × 44 px**; hover must never be the only way to access a function.
- Navigation, filters, document selection, dialogs, and confirmations must be keyboard-operable.
- Mobile navigation and filters use `aria-expanded` and unambiguous labels.
- Dynamic result and status changes are marked up semantically; toast messages use a live region.
- Forms validate input and provide clear feedback, especially before approval or deletion.
- Destructive actions require confirmation and unambiguous burgundy styling.
- No zoom restrictions: do not use `user-scalable=no` or `maximum-scale=1`.
- A viewport meta tag is required.
- Use semantic z-index layers: header 20, toast 50, skip link 60; no arbitrary maximum values.
- A skip link provides direct access to the main content.

## 10. Technical Layout Rules

- Base CSS rules are written for mobile; desktop rules are placed in `min-width` media queries.
- Use CSS Grid for two-dimensional areas and Flexbox for one-dimensional alignment.
- Always constrain flexible columns with `minmax(0, …)` to prevent content overflow.
- `box-sizing: border-box` applies globally.
- Page and header containers use `width: 100%`, `max-width`, and automatic horizontal margins.
- Long titles and URLs wrap in a controlled manner; important information must not be clipped.
- The page container uses a minimum height based on `100dvh`; row content must still not be artificially stretched vertically.
- Colors are not reinvented directly within components; they are routed through semantic tokens.
- The base layout requires no external font or image dependencies.

## 11. Acceptance Criteria

A design change is accepted only when all of the following requirements are met:

1. There is no horizontal page overflow at **375, 768, 1024, 1440, 2560, 3840, and 11600 px**.
2. No visible element extends beyond the viewport; URLs and long document titles wrap correctly.
3. Mobile navigation and filters can be opened, closed, and operated by keyboard.
4. Search, filter reset, document switching, the duplicate dialog, and license validation produce verifiable results.
5. On 4K and ultra-wide displays, the workspace remains centered and no wider than 2240 px.
6. Filter fields and buttons retain their defined heights and are not stretched by the page grid.
7. Focus, hover, active, disabled, empty, dialog, and error states are visibly designed.
8. The page produces no browser console errors and no failed resource requests.
9. In addition to technical measurements, the presentation is visually checked on phone, tablet, desktop, and large-screen layouts.
10. The documentation and the design values actually used remain synchronized.

## 12. Project References

- Page structure: `index.html`
- Design tokens and layout: `src/styles.css`
- Interactions and states: `src/main.js`
- Selected logo mark: `Fact-Spreader_Logo_RGB-Haken.svg`

If this specification conflicts with a later design decision, document the decision here first and then apply it consistently across the components.
