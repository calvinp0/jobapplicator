import { forwardRef, useId } from "react";
import type { ReactNode } from "react";

interface DiscoverSectionProps {
  title: string;
  description?: ReactNode;
  busy?: boolean;
  children: ReactNode;
}

/**
 * Same markup and classes as the shared `SectionCard`, with two additions the
 * Discover page needs: the section is a named landmark (`aria-labelledby`),
 * and the heading can take focus, so focus has somewhere sensible to land
 * after the last row of a list is removed.
 */
export const DiscoverSection = forwardRef<HTMLHeadingElement, DiscoverSectionProps>(
  function DiscoverSection({ title, description, busy, children }, headingRef) {
    const headingId = useId();
    return (
      <section className="section-card" aria-labelledby={headingId}>
        <header className="section-card-header">
          <div className="section-card-titles">
            <h3 id={headingId} ref={headingRef} tabIndex={-1}>
              {title}
            </h3>
            {description ? (
              <p className="section-card-description">{description}</p>
            ) : null}
          </div>
        </header>
        <div className="section-card-body" aria-busy={busy ? "true" : undefined}>
          {children}
        </div>
      </section>
    );
  },
);
