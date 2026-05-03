

export const index = 8;
let component_cache;
export const component = async () => component_cache ??= (await import('../entries/pages/login/_page.svelte.js')).default;
export const imports = ["_app/immutable/nodes/8.NG-hZv_H.js","_app/immutable/chunks/B3FghTtA.js","_app/immutable/chunks/CSj5gbgZ.js"];
export const stylesheets = [];
export const fonts = [];
