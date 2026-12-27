const fs = require("node:fs");
fs.copyFileSync("node_modules/htmx.org/dist/htmx.min.js", "static/htmx.min.js");
fs.copyFileSync("node_modules/htmx.org/LICENSE", "static/htmx-LICENSE.txt");
