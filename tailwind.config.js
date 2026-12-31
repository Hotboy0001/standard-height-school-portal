module.exports = {
  content: ["./templates/**/*.html", "./static/portal.js"],
  theme: {extend: {
    colors: {academic:"var(--primary)",canvas:"var(--canvas)",surface:"var(--surface)",ink:"var(--ink)",
      muted:"var(--muted)",line:"var(--line)",pass:"var(--pass)",pending:"var(--pending)",flagged:"var(--flag)"},
    fontFamily: {sans:["var(--body)"],serif:["var(--display)"]},
    borderRadius: {control:"var(--radius-control)"},
    transitionDuration: {interface:"var(--motion-duration)"},
    transitionTimingFunction: {interface:"var(--motion-ease)"}
  }},
  corePlugins: {outlineStyle:false},
  plugins: []
};
