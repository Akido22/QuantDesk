import type { ReactNode } from "react";

interface CardProps {
  children: ReactNode;
  className?: string;
}

export function Card({ children, className = "" }: CardProps) {
  return (
    <section
      className={`rounded-xl border border-ink-700/80 bg-ink-900/80 p-5 shadow-lg shadow-black/20 ${className}`}
    >
      {children}
    </section>
  );
}
