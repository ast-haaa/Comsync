"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV_ITEMS = [
  { href: "/", label: "Live Session" },
  { href: "/tasks", label: "Tasks" },
  { href: "/handovers", label: "Handovers" },
] as const;

function WaveformLogo() {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
      className="shrink-0 text-[#FFFFFF]"
    >
      <rect x="2" y="8" width="2" height="4" rx="1" fill="currentColor" opacity="0.55" />
      <rect x="5.5" y="5" width="2" height="10" rx="1" fill="currentColor" opacity="0.82" />
      <rect x="9" y="2.5" width="2" height="15" rx="1" fill="currentColor" />
      <rect x="12.5" y="5.5" width="2" height="9" rx="1" fill="currentColor" opacity="0.82" />
      <rect x="16" y="7.5" width="2" height="5" rx="1" fill="currentColor" opacity="0.55" />
    </svg>
  );
}

export function TopNav() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-30 border-b border-[#2A2A2A] bg-[#0B0B0B]">
      <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
        <Link
          href="/"
          className="flex shrink-0 items-center gap-2.5 text-sm font-semibold tracking-tight text-[#FFFFFF] transition-opacity hover:opacity-85"
        >
          <WaveformLogo />
          <span>ShiftRelay</span>
        </Link>

        <nav aria-label="Primary navigation" className="flex items-center gap-1">
          {NAV_ITEMS.map((item) => {
            const isActive =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);

            return (
              <Link
                key={item.href}
                href={item.href}
                className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition-colors sm:text-[13px] ${
                  isActive
                    ? "border border-[#383838] bg-[#1A1A1A] text-[#FFFFFF]"
                    : "border border-transparent text-[#BDBDBD] hover:bg-[#161616] hover:text-[#FFFFFF]"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
