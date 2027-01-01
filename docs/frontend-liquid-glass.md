# Frontend shell and sign-in

This change uses the repository's Django templates and locally compiled Tailwind. There is no JavaScript framework or shader package. The shader is exclusive to sign-in. Portal data and forms remain solid.

## Audit

References below point to the **pre-change** files at `9ed20b1`.

| Issue | Evidence | Resolution |
| --- | --- | --- |
| Campus photograph competes with the school identity and requires an attribution link. | `templates/auth/signin.html:15–20`, `static/shell.css:111` | Replace the photograph with a restrained navy and brass optical field and school wordmark. |
| Text contrast depends on the photo crop and scrim. | `static/shell.css:113–129` | Use controlled dark backing and a light panel with explicit text colors. |
| Five equal-width account choices become cramped on phones. | `static/shell.css:154–162,194–207` | Wrap choices into a three/two arrangement on narrow screens. |
| Account choices disappear without JavaScript. | `templates/auth/role_switcher.html:1`, `static/signin.js:20` | Render native radio controls by default and enhance their hints. |
| Public pages and sign-in load portal operations styles. | `templates/base.html:2` | Load operations styles in the portal layout only. |

The previous glass blur was already limited to selected surfaces. Scroll cost was a risk to guard against, not a measured frame-rate regression.

## Implementation map

Line references are to the updated files.

| File | Change |
| --- | --- |
| `templates/auth/signin.html:11–27,28–54` | Sign-in stage, single glass panel, heading hierarchy, CSRF form, errors and recovery. |
| `templates/auth/role_switcher.html:1–13` | Native account-type radio group with or without JavaScript. |
| `static/signin.js:15–53` | Hint updates, password toggle, submission state, alert focus and history restoration. |
| `static/glass-atmosphere.js:5–49,51–113` | Vertex/fragment shaders, grain, folds, rim light, pointer and lifecycle listeners. |
| `static/glass-atmosphere.js:115–176,178–241` | WebGL2 allocation, DPR and pixel caps, visibility pause, frame pacing and resource cleanup. |
| `static/atmosphere-fallback.svg:1–26` | Static gradient artwork and grain for unavailable or disabled WebGL. |
| `templates/base.html:4–22`, `templates/portal/base.html:4–24` | Shared header, optional SVG definition block, portal-only styles, navigation and account session. |
| `templates/partials/card.html:1–4`, `templates/partials/filter_bar.html:1–11` | Shared record card and labeled HTMX roster filter. |
| `static/shell.css:2–45,47–85` | Material tokens, support checks, navigation, solid cards and floating filters. |
| `static/shell.css:88–159,161–196` | Login layout, controls, narrow screens, reduced transparency/motion and print fallback. |
| `assets/site.css:5–34,36–87` | Solid data palette, typography, numeric alignment, controls and focus styles. |
| `tailwind.config.js:2–27`, `static/site.css:1` | Local Tailwind utilities and generated production CSS. |
| `templates/partials/glass_filters.html:1–9` | Optional SVG displacement definition. |
| `static/print.css:1–36` | Black-on-white report and broadsheet printing. |
| `portal/test_frontend_shell.py:5–28`, `tools/verify_glass.mjs:1–133` | Django template checks and local Chromium smoke checks. |

The account selector supplies a hint only. Django still authenticates the submitted credentials and controls authorization. Admin, Teacher, Student, Parent and Bursar follow the existing hints in `portal/forms.py:7–17`.

## Material and performance

Use `glass-surface` only on entry or floating chrome. Put `glass-surface glass-dialog` on a dialog shell when needed. Keep tables, forms and record cards solid. The optional `glass-refract` class requires including `partials/glass_filters.html` in the base template's `glass_filters` block. Leave refraction off where browser rendering is inconsistent.

Tailwind exposes `bg-glass-solid`, `bg-glass-tint`, `border-glass-line`, `shadow-glass-rim`, `shadow-glass-panel`, `backdrop-blur-glass` and `backdrop-blur-toolbar`. Prefer the surface class for its fallback behavior.

The shader caps DPR at 1.5, canvas area at 1.3 million pixels and drawing at approximately 30 fps. It pauses when hidden or offscreen and frees GPU resources on removal. Reduced motion, data saving and low reported CPU/memory capabilities select the static artwork. Browser capability reports are approximate. Small screens also disable backdrop blur.

Calculated WCAG contrast for ink on the darkest possible 90% auth tint is about 11.47:1. Muted text on that tint is about 5.46:1. White on the primary button is about 11.42:1. Check rendered states and artwork on target devices as well.

## Verification

- [x] `npm.cmd run build` on Windows
- [x] `python manage.py check` and `python manage.py test portal --noinput`
- [x] Chromium desktop and 390px mobile layout, role hints, password toggle, WebGL rendering, reduced motion and no horizontal overflow
- [ ] Verify keyboard-only navigation and screen-reader announcements on target devices
- [ ] Check Safari and Firefox blur, focus, no-WebGL fallback and optional refraction
- [ ] Measure scrolling on a budget phone and low-power laptop, especially gradebooks and attendance matrices
- [ ] Inspect A4 report and landscape broadsheet print previews

For the local Chromium smoke test, start Django on port 8765 and set `CHROME_PATH` to a Chromium executable. Run `node tools/verify_glass.mjs` with Node 24. Set `SHIS_REQUIRE_WEBGL=1` to require a working shader, or `SHIS_SCREENSHOT_DIR` to save screenshots. `SHIS_URL` overrides the sign-in URL. The test enables software WebGL for headless Chromium only.

Run `npm run build` after changing Tailwind inputs. Deploy the compiled `static/site.css` with the other static files and run `python manage.py collectstatic --noinput` for a deployment using collected assets. Ensure Nginx serves the deployed static directory.
