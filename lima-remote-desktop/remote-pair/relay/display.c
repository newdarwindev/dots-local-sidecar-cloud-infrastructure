/* Inspect only the FreeRDP child embedded in this launcher’s private X server. */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

static Display *screen;
int place_window(Window frame, unsigned long index) {
    if (!screen) screen = XOpenDisplay(NULL);
    if (!screen) return 0;
    Atom property = XInternAtom(screen, "_NET_WM_DESKTOP", False);
    XChangeProperty(screen, frame, property, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&index, 1);
    XSync(screen, False);
    return 1;
}
unsigned long desktop_root(void) {
    if (!screen) screen = XOpenDisplay(NULL);
    return screen ? DefaultRootWindow(screen) : 0;
}

static int failed;
static int xerror(Display *d, XErrorEvent *event) {
    failed = 1;
    return 0;
}

/* Return flags for a mapped child and a viewable child. No screen pixels are read. */
int check_child(unsigned long parent, int width, int height, int probe) {
    if (!screen) screen = XOpenDisplay(NULL);
    if (!screen) return -1;
    int (*previous)(Display *, XErrorEvent *) = XSetErrorHandler(xerror);
    failed = 0;
    Window root, owner, *children = NULL;
    unsigned int n = 0;
    int state = 0;
    if (XQueryTree(screen, parent, &root, &owner, &children, &n)) {
        for (unsigned int i = 0; i < n; i++) {
            XWindowAttributes a;
            Window child = children[i];
            if (!XGetWindowAttributes(screen, child, &a) || a.class != InputOutput ||
                a.width < 200 || a.height < 150 || a.map_state == IsUnmapped) continue;
            /* FreeRDP waits for its first VisibilityNotify before it can
               finish setup. XFCE sends none to an unmapped workspace.
               Report the actual obscured state until FreeRDP registers
               its WM protocols after that wait. */
            Atom *protocols = NULL;
            int count = 0;
            int initialized = XGetWMProtocols(screen, child, &protocols, &count) && count;
            if (protocols) XFree(protocols);
            if (!initialized) {
                if (a.map_state == IsUnviewable) {
                    XEvent visibility = {0};
                    visibility.xvisibility.type = VisibilityNotify;
                    visibility.xvisibility.display = screen;
                    visibility.xvisibility.window = child;
                    visibility.xvisibility.state = VisibilityFullyObscured;
                    XSendEvent(screen, child, False, VisibilityChangeMask, &visibility);
                }
                break;
            }
            state = a.map_state == IsViewable ? 2 : 1;
            if (a.width != width || a.height != height || a.x || a.y)
                XMoveResizeWindow(screen, child, 0, 0, width, height);
            if (state == 2 && parent == DefaultRootWindow(screen)) {
                int revert;
                Window current;
                XGetInputFocus(screen, &current, &revert);
                if (current != child)
                    XSetInputFocus(screen, child, RevertToParent, CurrentTime);
            }
            if (probe) {
                XEvent event = {0};
                event.xexpose.type = Expose;
                event.xexpose.display = screen;
                event.xexpose.window = child;
                event.xexpose.width = event.xexpose.height = 2;
                XSendEvent(screen, child, False, ExposureMask, &event);
            }
            break;
        }
    }
    if (children) XFree(children);
    XSync(screen, False);
    XSetErrorHandler(previous);
    return failed ? -1 : state;
}
