---
name: add-screen
description: "Use when adding, moving or removing a screen, a page, or a tab of the app."
---

# Add a screen

1. **Scaffold:** `make new-screen NAME=<name> ROLES=<role>,<role>` (`ENTITY=<entity>` when it is the one canonical page for something; `AT=/orders/new` for another address than its name). It writes the route, the entry in `frontend/src/app/nav.ts`, the link helper in `frontend/src/shared/links.ts` and the states.
2. **The page of one thing,** such as one order: `make new-screen NAME=order UNDER=orders ROLES=<role>,<role>` opens at the address of `orders` and then the order's number. It is a screen like any other, but no menu shows it: link to it from `orders` with `orderLink(order.id)`, or `make verify` says nobody can reach it. Its "empty" is: there is no such thing (the server answered 404). A form that belongs to a list is out of the menu the same way: `NAME=new_order UNDER=orders AT=/orders/new`. A page that opens from outside, such as from an email, says so in its entry: `openedFrom: "the order email"`.
3. **One source:** a screen's label, path and roles live in `frontend/src/app/nav.ts` only. Read a label with `screenById(id)?.label`; link with the helper. A feature can't read the map: its route file passes the label in. Relative imports only: the boundary check judges a file by its path.
4. **Roles:** list only those that should see it. The server enforces the same map, and hiding a menu item protects nothing. `make api` rewrites the generated menu snapshots after you change a screen's roles: check the diff shows it only where you meant it.
5. **States:** loading, empty and error, each built, on a screen that shows data (a form that only sends has `states: []`); long text and many items too. An open screen asks the server again every half minute: show the error state for `isLoadingError`, so one failed refresh never wipes the page, and never let new data overwrite what somebody is typing. The `design` skill has the rest.
6. **Impact:** `make screens NAME=<name>` lists every link that points here, and the pages under it. A page that is replaced goes away whole, in the same change: its route file, its entry, its helper and its feature folder. Then `make api` rewrites the route tree and the menus. `make verify` names what no page uses any more.
7. **Its old address:** people saved links to it, so name it in `movedFrom` of the screen that took its place, in `frontend/src/app/nav.ts`: the list of products has ["/stock"], the page of one product ["/stock/$productId"], with the same `$` names as the new address. It leads on by itself, with its numbers and its search, also for somebody who signs in first. Do the same when only the address changes. Where the new page reads its search by other names, read the old ones too.
