module.exports = {
  content: ["./templates/**/*.html", "./static/{portal,signin}.js"],
  theme: {
    extend: {
      colors: {
        "glass-solid": "var(--glass-solid)",
        "glass-line": "var(--glass-hairline)",
        academic: "var(--primary)",
        canvas: "var(--canvas)",
        surface: "var(--surface)",
        ink: "var(--ink)",
        muted: "var(--muted)",
        line: "var(--line)",
        pass: "var(--pass)",
        pending: "var(--pending)",
        flagged: "var(--flag)",
      },
      fontFamily: { sans: ["var(--body)"], serif: ["var(--display)"] },
      borderRadius: { control: "var(--radius-control)", shell: "var(--shell-radius)" },
      transitionDuration: { interface: "var(--motion-duration)" },
      transitionTimingFunction: { interface: "var(--motion-ease)" },
    },
  },
  corePlugins: { outlineStyle: false },
  plugins: [],
};
