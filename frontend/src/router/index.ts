import {
  createRouter,
  createWebHistory,
  type Router,
  type RouterHistory,
  type RouteRecordRaw,
} from "vue-router";

import { sanitizeRedirect } from "@/composables";
import { useSessionStore } from "@/stores";

export const appRoutes: readonly RouteRecordRaw[] = [
  {
    path: "/login",
    name: "login",
    component: () => import("@/views/LoginView.vue"),
    meta: { anonymousOnly: true },
  },
  {
    path: "/register",
    name: "register",
    component: () => import("@/views/RegisterView.vue"),
    meta: { anonymousOnly: true },
  },
  {
    path: "/",
    name: "home",
    component: () => import("@/views/ConversationWorkspaceView.vue"),
    meta: { requiresAuth: true },
  },
  {
    path: "/c/:conversationId([1-9][0-9]*)",
    name: "conversation",
    component: () => import("@/views/ConversationWorkspaceView.vue"),
    meta: { requiresAuth: true },
  },
  {
    path: "/:pathMatch(.*)*",
    name: "not-found",
    component: () => import("@/views/NotFoundView.vue"),
    meta: { requiresAuth: true },
  },
];

export function createAppRouter(
  history: RouterHistory = createWebHistory(),
): Router {
  const router = createRouter({
    history,
    routes: [...appRoutes],
  });
  router.beforeEach(async (to) => {
    const session = useSessionStore();
    if (session.status === "unknown") {
      try {
        await session.bootstrap();
      } catch {
        if (session.status === "unknown") {
          return true;
        }
      }
    }
    if (to.meta.requiresAuth === true && session.status === "anonymous") {
      const redirect = sanitizeRedirect(to.fullPath);
      return {
        name: "login",
        query: redirect === "/" ? {} : { redirect },
      };
    }
    if (to.meta.anonymousOnly === true && session.status === "authenticated") {
      return sanitizeRedirect(to.query.redirect);
    }
    return true;
  });
  return router;
}
