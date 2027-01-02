// While a release goes on, two versions answer (docs/deploy.md). A page of one may ask the other for its script or its
// styles, which aren't there, and would stay white or bare: then it is loaded again, a few times, a second apart.
// A file of its own, before all others: the one that is missing can't do it.
addEventListener(
  "error",
  ({ target }) => {
    const address =
      target instanceof HTMLScriptElement
        ? target.src
        : target instanceof HTMLLinkElement && target.href;
    if (!address || !address.startsWith(`${location.origin}/assets/`)) return; // somebody else's script may fail
    const tries = Number(sessionStorage.getItem("reloads") ?? 0);
    if (tries >= 5) return;
    sessionStorage.setItem("reloads", String(tries + 1));
    setTimeout(() => location.reload(), 1000);
  },
  true,
);
// A page that stays is a page that works: the next release may count from nothing.
setTimeout(() => sessionStorage.removeItem("reloads"), 10_000);
