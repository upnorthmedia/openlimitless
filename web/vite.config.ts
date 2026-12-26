import { readFileSync } from "node:fs";
import { basename } from "node:path";
import { defineConfig } from "vite";

const server = `http://127.0.0.1:${process.env.OPENLIMITLESS_PORT ?? 8080}`;

export default defineConfig({
  // index.html is the only file outside assets/, and the server has a route for each of the two.
  publicDir: false,
  build: {
    target: ["safari18", "chrome128", "firefox130"],
    // The page's Content-Security-Policy allows files from the server and nothing written into the page.
    assetsInlineLimit: 0,
    license: { fileName: "assets/licenses.md" },
  },
  plugins: [
    {
      name: "licenses",
      generateBundle() {
        for (const path of ["../design/fonts/OFL.txt", "src/icon-licenses.txt"]) {
          const source = readFileSync(new URL(path, import.meta.url), "utf8");
          this.emitFile({ type: "asset", fileName: `assets/${basename(path)}`, source });
        }
      },
    },
  ],
  server: {
    fs: { allow: ["..", "../design"] },
    proxy: { "/v1": server },
  },
});
