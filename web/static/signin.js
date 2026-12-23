"use strict";
choose();
(function draw() {
  document.body.replaceChildren(h("main", {class: "signin"}, logo(), h("h1", {}, "Recover"), h("p", {class: "muted"}, tr("Find and restore deleted emails")), h("p", {}, tr("Sign in to your mail first, then open Recover again.")),
    h("div", {class: "row"}, h("a", {class: "btn main", href: "/"}, tr("Mailbox sign-in")), h("a", {class: "btn", href: "/domainadmin"}, tr("Domain admin")), h("a", {class: "btn", href: "/admin"}, tr("Administrator"))), h("div", {class: "tools"}, languages(draw), themes())));
})();
