/**
 * Browser translation tools (Google Translate, Safari translate) and some extensions replace text nodes
 * with their own wrappers. React then calls removeChild/insertBefore on a node that is no longer a child of
 * its parent and throws "NotFoundError: Failed to execute 'removeChild' on 'Node'" (Safari: "The object can
 * not be found here."), which unmounts the whole app. This is the widely used workaround from
 * https://github.com/facebook/react/issues/11538#issuecomment-417504600: tolerate the mismatch instead of throwing.
 */
let installed = false;

export function installDomMutationGuard(): void {
    if (installed || typeof Node !== 'function' || !Node.prototype) return;
    installed = true;

    const originalRemoveChild = Node.prototype.removeChild;
    Node.prototype.removeChild = function <T extends Node>(this: Node, child: T): T {
        if (child.parentNode !== this) {
            console.warn('Cannot remove a child from a different parent (likely a browser translation tool)', child, this);
            return child;
        }
        return originalRemoveChild.call(this, child) as T;
    };

    const originalInsertBefore = Node.prototype.insertBefore;
    Node.prototype.insertBefore = function <T extends Node>(this: Node, newNode: T, referenceNode: Node | null): T {
        if (referenceNode && referenceNode.parentNode !== this) {
            console.warn('Cannot insert before a reference node from a different parent (likely a browser translation tool)', referenceNode, this);
            return newNode;
        }
        return originalInsertBefore.call(this, newNode, referenceNode) as T;
    };
}
