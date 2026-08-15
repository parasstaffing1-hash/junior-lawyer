/* Ribbon command handlers.
 *
 * The ribbon currently surfaces a single button that opens the task pane —
 * every command lives in the pane, where the matter picker and the selection
 * are available. When the AppSource packaging pass lands, each ribbon button
 * below can dispatch directly to the matching task-pane command by posting a
 * message to the pane's window.
 */
/* global Office */
"use strict";

Office.onReady(() => {
  Office.actions.associate("taskpane-open", () => {
    Office.addin.showTaskpane();
  });
});
