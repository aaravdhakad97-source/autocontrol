/** Runs in <head> before the page paints, so the saved theme never flashes the wrong one (default: light). */
export const THEME_KEY = "lumisk-theme";

export const THEME_SCRIPT = `try{var t=localStorage.getItem('${THEME_KEY}')||'light';if(t==='system'){t=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'}document.documentElement.dataset.theme=t}catch(e){document.documentElement.dataset.theme='light'}`;
