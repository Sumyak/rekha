// While a release goes on, two versions answer (docs/deploy.md). A page of one may ask the other for its script or its
// styles, which aren't there, and would stay white or bare: then it is loaded again, a few times, a second apart.
// A file of its own, before all others: the one that is missing can't do it.
addEventListener(
  "error",
  ({ target }) => {
    if (!(target instanceof HTMLScriptElement || target instanceof HTMLLinkElement)) return;
    const tries = Number(sessionStorage.getItem("reloads") ?? 0);
    if (tries >= 5) return;
    sessionStorage.setItem("reloads", String(tries + 1));
    setTimeout(() => location.reload(), 1000);
  },
  true,
);
addEventListener("load", () => {
  if (document.getElementById("root")?.hasChildNodes()) sessionStorage.removeItem("reloads");
});
