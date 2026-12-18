# Modernizing an existing Streamlit app

Use this only when the user explicitly asks to modernize an app.

If the app isn't on the latest Streamlit, first ask the user whether to upgrade the app's Streamlit requirement to the latest version, and if they agree, upgrade it ([environment-setup.md](environment-setup.md)). After the upgrade, re-read the skill's `SKILL.md` and its references, including this one, from the newly installed Streamlit, which can include newer features and guidance. Then analyze the whole app, not only the file in view, show the user a short plan that names the riskiest changes (such as moving to `st.navigation` or rewriting charts), and wait for them to confirm.

1. **Best practices:** apply the [quick reference](../SKILL.md#best-practices-quick-reference) and [best-practices.md](best-practices.md). Drop deprecated APIs, replace third-party components and custom HTML where a native command covers the same behavior ([third-party-components.md](third-party-components.md)), and fix copy and accessibility (sentence casing, Material Symbols, no empty labels).
2. **Performance:** caching (e.g., `refresh_mode="background"` on caches with a `ttl`), `st.skeleton`, fragments (e.g., `parallel=True`), and forms ([performance.md](performance.md)).
3. **Newer features where they fit:** for example `st.navigation` ([multipage-apps.md](multipage-apps.md)), `st.segmented_control`/`st.pills` ([selection-widgets.md](selection-widgets.md)), `st.menu_button` and side-drawer dialogs (`@st.dialog(position=...)`, [layouts.md](layouts.md)), `ButtonColumn` and `MultiselectColumn` ([data-display.md](data-display.md)), `bind="query-params"` for values that are safe to share ([session-state.md](session-state.md)), and streaming and compact thinking or step expanders in chat apps ([chat-ui.md](chat-ui.md)). See [api-reference.md](api-reference.md) for others.
4. **Layouts:** `st.card` for titled panels, bordered containers for untitled groups, horizontal containers and `st.grid`, aligned rows, and secondary details in popovers or dialogs ([layouts.md](layouts.md), [design.md](design.md)).
5. **Charts:** move to `st.echarts_chart` where feasible, one engine per page ([charts.md](charts.md#choose-a-chart-command)).
6. **Theme:** keep an existing brand theme or `theme.base`; otherwise add one that fits the app's domain, starting from `assets/templates/themes/configs/` ([theme.md](theme.md)). For dashboards, aim for the `dashboard-revenue` template and the `bi-dashboard` theme ([dashboards.md](dashboards.md)).
7. **Code organization:** split a large single-file app into modules where [code-organization.md](code-organization.md) calls for it.

Keep features, widget keys, query parameters, page URLs, and data logic intact, and verify every page as in [Step 4](../SKILL.md#step-4-verify-the-change-in-the-running-app).
