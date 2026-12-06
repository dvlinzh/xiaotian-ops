import { Suspense, useMemo, useRef } from "react";
import type { Location } from "react-router-dom";
import type { Action } from "@remix-run/router";
import {
  Navigate,
  UNSAFE_LocationContext,
  UNSAFE_RouteContext,
  matchRoutes,
  parsePath,
  useLocation,
} from "react-router-dom";

import type { User } from "../types";
import { PageSkeleton, SkeletonWorkbench } from "../components/ui/Skeleton";
import { ADMIN_ROUTE_OBJECTS, FILL_PATHS, skeletonForPath } from "./admin-routes";
import { homeFor } from "./page-roles";
import { useTabs } from "./tabs";

/**
 * 一个标签 = 一棵常驻的页面树：切走只是 hidden，组件、滚动位置、表单状态都留着。
 * 这里手动 matchRoutes 而不是 useRoutes：useRoutes 会按"当前"所在父路由做相对匹配，
 * 而每个标签要按它自己停住的地址渲染，跟外面地址无关。
 */
function PaneView({ path, active }: { path: string; active: boolean }) {
  const here = useLocation();
  // 当前标签跟着真实地址走（页面内改 query、跳子页都能响应）；后台标签停在自己最后待的地址
  const frozen = useMemo(() => ({ ...parsePath(path), state: null, key: path }) as Location, [path]);
  const location = active ? here : frozen;
  const matches = useMemo(() => matchRoutes(ADMIN_ROUTE_OBJECTS, location.pathname) ?? [], [location.pathname]);
  const matched = matches[matches.length - 1];
  if (!matched) return null;
  return (
    <UNSAFE_RouteContext.Provider value={{ outlet: null, matches, isDataRoute: false } as never}>
      <UNSAFE_LocationContext.Provider value={{ location, navigationType: "POP" as Action }}>
        {matched.route.element}
      </UNSAFE_LocationContext.Provider>
    </UNSAFE_RouteContext.Provider>
  );
}

function PaneFallback({ path }: { path: string }) {
  const preset = skeletonForPath(parsePath(path).pathname ?? "/");
  if (preset === "workbench") return <SkeletonWorkbench />;
  return <PageSkeleton preset={preset} label="正在加载页面" />;
}

export default function AdminPanes({ user }: { user: User | null }) {
  const { tabs, activeKey } = useTabs();
  const here = useLocation();
  const home = homeFor(user);
  const atHome = here.pathname === home;
  /** 第一次点开才真正挂载：恢复八个标签时不至于一上来就把八个页面的接口全打一遍 */
  const seen = useRef<Set<string>>(new Set());
  if (activeKey) seen.current.add(activeKey);
  seen.current = new Set([...seen.current].filter((key) => tabs.some((tab) => tab.key === key)));

  // 首页不占标签：它自己常驻一页，标签为零时就是它在显示
  // 地址既不是首页、也没落到任何导航项上（手输错地址）：送回首页
  if (!activeKey && !atHome) return <Navigate to={home} replace />;

  return (
    <>
      <main className="admin-main" hidden={!atHome}>
        <Suspense fallback={<PaneFallback path={atHome ? here.pathname + here.search : home} />}>
          <PaneView path={atHome ? here.pathname + here.search : home} active={atHome} />
        </Suspense>
      </main>
      {tabs.map((tab) => {
        const on = tab.key === activeKey && !atHome;
        return (
          <main
            key={tab.key}
            className={`admin-main${FILL_PATHS.has(tab.key) ? " admin-main--fill" : ""}`}
            hidden={!on}
          >
            {seen.current.has(tab.key) ? (
              <Suspense fallback={<PaneFallback path={tab.path} />}>
                <PaneView path={tab.path} active={on} />
              </Suspense>
            ) : null}
          </main>
        );
      })}
    </>
  );
}
