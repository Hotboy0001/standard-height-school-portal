const fs = require("node:fs");
fs.copyFileSync("node_modules/htmx.org/dist/htmx.min.js", "static/htmx.min.js");
fs.writeFileSync("static/htmx-LICENSE.txt", fs.readFileSync("node_modules/htmx.org/LICENSE", "utf8").replace(/\r\n/g, "\n"));
