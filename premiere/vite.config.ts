import { defineConfig } from "vite";

export default defineConfig({
  publicDir: false,
  build: {
    emptyOutDir: true,
    lib: {
      entry: "src/index.ts",
      formats: ["cjs"],
      fileName: () => "index.js"
    },
    rolldownOptions: {
      external: ["premierepro", "uxp"],
      output: {
        exports: "none"
      }
    },
    sourcemap: false,
    target: "es2020"
  }
});
