/*
 * A part of a form that only matters while another field says so.
 *
 * The part names the field by its id and shows while the field is set:
 *
 *   data-zeigen-wenn="<id>"         while the box is ticked or the field has
 *                                   a value
 *   data-zeigen-wenn-nicht="<id>"   while it is not. An "or create new" part
 *                                   under a selection, for instance.
 *
 * With 'data-zeigen-wenn' a value can narrow it down:
 *
 *   data-zeigen-gleich="<value>"    only while the field holds that value
 *   data-zeigen-ausser="<value>"    only while it holds another one. Compared
 *                                   with the stored value and not with the one
 *                                   at loading: a rejected form comes back with
 *                                   the new value chosen, and the part has to
 *                                   stand there.
 *
 * Hidden, not emptied: whoever changes their mind back finds what they typed.
 * The server decides by the same field and ignores what does not count.
 * Without JavaScript every part stays visible. Tom Select reports its choice
 * on the original <select>, so the field is always the one with the id.
 *
 * What hides by a field crispy-forms wraps itself ('role_choice.js'), or
 * empties what it hides ('password_choice.js', the quantities of the count
 * list), keeps its own script.
 */
(function () {
  function gesetzt(feld) {
    return feld.type === "checkbox" ? feld.checked : Boolean(feld.value);
  }

  function sichtbar(teil, feld) {
    const angaben = teil.dataset;
    if (angaben.zeigenWennNicht !== undefined) return !gesetzt(feld);
    if (angaben.zeigenGleich !== undefined)
      return feld.value === angaben.zeigenGleich;
    if (angaben.zeigenAusser !== undefined)
      return feld.value !== angaben.zeigenAusser;
    return gesetzt(feld);
  }

  for (const teil of document.querySelectorAll(
    "[data-zeigen-wenn], [data-zeigen-wenn-nicht]",
  )) {
    const feld = document.getElementById(
      teil.dataset.zeigenWenn ?? teil.dataset.zeigenWennNicht,
    );
    if (!feld) continue;
    const richten = () => {
      teil.hidden = !sichtbar(teil, feld);
    };
    feld.addEventListener("change", richten);
    richten();
  }
})();
