

export const index = 0;
let component_cache;
export const component = async () => component_cache ??= (await import('../entries/pages/_layout.svelte.js')).default;
export const universal = {
  "ssr": false,
  "prerender": false
};
export const universal_id = "src/routes/+layout.ts";
export const imports = ["_app/immutable/nodes/0.nYQIyvzb.js","_app/immutable/chunks/B3FghTtA.js","_app/immutable/chunks/CSj5gbgZ.js","_app/immutable/chunks/_CGE2c-h.js","_app/immutable/chunks/0AQs4bFN.js"];
export const stylesheets = ["_app/immutable/assets/0.x6oNY5s7.css"];
export const fonts = [];
