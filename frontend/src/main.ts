import { createPinia } from "pinia";
import { createApp } from "vue";
import {
  ElDrawer,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
} from "element-plus";

import "element-plus/theme-chalk/base.css";
import "element-plus/theme-chalk/el-overlay.css";
import "element-plus/theme-chalk/el-drawer.css";
import "element-plus/theme-chalk/el-popper.css";
import "element-plus/theme-chalk/el-dropdown.css";
import "element-plus/theme-chalk/el-dropdown-menu.css";
import "element-plus/theme-chalk/el-dropdown-item.css";
import "@/styles/global.css";

import App from "./App.vue";
import { initTheme, installAuthLifecycle } from "./composables";
import { createAppRouter } from "./router";

initTheme();

const app = createApp(App);
const pinia = createPinia();
app.use(pinia);
const router = createAppRouter();
installAuthLifecycle(router);
app.use(router);
app.component("ElDrawer", ElDrawer);
app.component("ElDropdown", ElDropdown);
app.component("ElDropdownMenu", ElDropdownMenu);
app.component("ElDropdownItem", ElDropdownItem);
app.mount("#app");
