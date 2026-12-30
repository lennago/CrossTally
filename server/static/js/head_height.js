/*
 * Measures the page header and writes its height as '--kopf-hoehe'.
 *
 * The column headers of a long list stick below it ('.kopf-fest' in
 * 'site.css'), and its height is not fixed: the title may wrap, the buttons
 * may slip into a second row. Without the script the variable stays 0, and
 * the column headers slide under the page header.
 */
(function () {
  const kopf = document.querySelector(".kopfleiste");
  if (!kopf || !window.ResizeObserver) return;
  new ResizeObserver(() => {
    document.documentElement.style.setProperty(
      "--kopf-hoehe",
      `${kopf.offsetHeight}px`,
    );
  }).observe(kopf);
})();
