# Editorial design

The public homepage uses a solid paper and navy composition. The sticky header
and floating portal filters are the only surfaces with backdrop blur. Fonts are
self-hosted Newsreader and Hanken Grotesk. Their SIL Open Font License files
are in `static/fonts/`.

## School crest and photography

The homepage uses the approved artwork in `assets/standard-height-logo.jpg`.
Run `python tools/export_school_crest.py` to regenerate its WebP versions and
SVG watermark. The SVG embeds the original artwork as a raster image to preserve
its appearance. It is not a hand drawn vector recreation.

`static/home-architecture.svg` is an unused illustration placeholder.
The previously available campus image shows another institution, so it is not
used as a photograph of Standard Height.

1. Obtain an approved school photograph, including any necessary permissions for
   identifiable students.
2. Save an optimized WebP or AVIF under `static/`.
3. Replace the image in `templates/public/home.html` with the new static path,
   meaningful alternative text, actual dimensions and an accurate caption.
4. Change `.home-photo-frame img` to `object-fit: cover` in
   `static/public-home.css` for a photographic crop.
5. Run `npm run build` and collect static files during deployment.

The design tokens live in `assets/site.css` and `static/shell.css`. The
homepage layout lives in `static/public-home.css`.
