/**
 * WCAG 4.1.2: an icon-only Material button (mat-icon-button / mat-mini-fab) that carries a matTooltip must also
 * carry an accessible name. matTooltip only adds aria-describedby, never a name.
 */
const BUTTON_ATTRS = new Set(["mat-icon-button", "mat-mini-fab"]);
const TOOLTIP_ATTRS = new Set(["matTooltip", "mattooltip"]);
const NAME_ATTRS = new Set(["aria-label", "aria-labelledby"]);

/** @param {{ name: string }[] | undefined} list */
const names = (list) => (list ?? []).map((a) => a.name);

module.exports = {
  meta: {
    type: "problem",
    docs: { description: "Require an accessible name on icon buttons that use matTooltip" },
    schema: [],
    messages: {
      missingName:
        "Icon button with matTooltip needs aria-label, [attr.aria-label] or aria-labelledby (matTooltip is not an accessible name)."
    }
  },
  create(context) {
    return {
      /** @param {any} node */
      Element(node) {
        const attrs = names(node.attributes);
        const inputs = names(node.inputs);
        const all = [...attrs, ...inputs];
        if (!all.some((n) => BUTTON_ATTRS.has(n))) return;
        if (!all.some((n) => TOOLTIP_ATTRS.has(n))) return;
        if (all.some((n) => NAME_ATTRS.has(n))) return;
        context.report({ loc: node.sourceSpan ? {
          start: { line: node.sourceSpan.start.line + 1, column: node.sourceSpan.start.col },
          end: { line: node.sourceSpan.start.line + 1, column: node.sourceSpan.start.col + 1 }
        } : undefined, messageId: "missingName", node });
      }
    };
  }
};
