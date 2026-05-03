import { d as derived, w as writable } from "./index.js";
function createUserStore() {
  const { subscribe, set } = writable(null);
  return {
    subscribe,
    load() {
      return;
    },
    save(token2) {
      return false;
    },
    clear() {
      set(null);
    }
  };
}
const userStore = createUserStore();
derived(userStore, ($u) => $u?.token ?? null);
export {
  userStore as u
};
