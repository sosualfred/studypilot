import {
  BookOpenIcon,
  CalendarRangeIcon,
  CameraIcon,
  GaugeIcon,
  HouseIcon,
  SettingsIcon,
  type LucideIcon,
} from "lucide-react";

export const APP_NAME = "StudyPilot";

export type NavItem = {
  to: "/" | "/capture" | "/plan" | "/courses" | "/usage" | "/settings";
  label: string;
  icon: LucideIcon;
  /** A tab on phones. The others sit under More. */
  tab: boolean;
  /** Path prefixes that belong to this area, so its pages keep it active. */
  paths: string[];
};

export const NAV: readonly NavItem[] = [
  { to: "/", label: "Home", icon: HouseIcon, tab: true, paths: [] },
  {
    to: "/capture",
    label: "Capture",
    icon: CameraIcon,
    tab: true,
    paths: ["/capture"],
  },
  {
    to: "/plan",
    label: "Plan",
    icon: CalendarRangeIcon,
    tab: true,
    paths: ["/plan"],
  },
  {
    to: "/courses",
    label: "Courses",
    icon: BookOpenIcon,
    tab: true,
    // An outline is reviewed from its course.
    paths: ["/courses", "/outlines"],
  },
  {
    to: "/usage",
    label: "Usage",
    icon: GaugeIcon,
    tab: false,
    paths: ["/usage"],
  },
  {
    to: "/settings",
    label: "Settings",
    icon: SettingsIcon,
    tab: false,
    paths: ["/settings"],
  },
];

/** The nav item whose area holds `pathname`, if any. */
export function navItemFor(pathname: string): NavItem | undefined {
  if (pathname === "/") return NAV[0];
  return NAV.find((item) =>
    item.paths.some((p) => pathname === p || pathname.startsWith(`${p}/`)),
  );
}

/** The document title: "Plan · StudyPilot", or the app name alone. */
export function pageTitle(page?: string): string {
  return page ? `${page} · ${APP_NAME}` : APP_NAME;
}
