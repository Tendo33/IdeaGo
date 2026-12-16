import { ArrowLeft, ArrowRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/lib/utils/useDocumentTitle'

export interface LegalSection {
  id: string
  title: string
  body: string
}

export interface LegalPageCopy {
  intro: string
  panelTitle: string
  panelBody: string
  navTitle: string
  summaryLabel: string
  summaryValue: string
  noteTitle: string
  noteBody: string
}

interface LegalDocumentProps {
  title: string
  lastUpdated: string
  copy: LegalPageCopy
  sections: LegalSection[]
}

/** Shared layout for the Terms and Privacy pages; each page supplies only its copy. */
export function LegalDocument({ title, lastUpdated, copy, sections }: LegalDocumentProps) {
  const { t } = useTranslation()
  useDocumentTitle(title)

  return (
    <div className="relative min-h-screen overflow-hidden bg-background px-4 pb-20 text-foreground">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.05]"
        style={{
          backgroundImage:
            'radial-gradient(circle at 1px 1px, var(--foreground) 1px, transparent 0), linear-gradient(135deg, color-mix(in oklab, var(--primary) 10%, transparent), transparent 38%)',
          backgroundSize: '28px 28px, 100% 100%',
        }}
      />
      <div className="absolute right-0 top-28 h-56 w-56 -translate-x-8 border-8 border-primary/20 bg-primary/10" aria-hidden="true" />
      <div className="absolute left-8 top-64 h-20 w-20 border-4 border-border bg-card shadow-lg" aria-hidden="true" />

      <article className="app-shell relative z-10 max-w-6xl">
        <header className="border-4 border-border bg-card shadow-xl">
          <div className="grid gap-8 p-6 md:grid-cols-[minmax(0,1.4fr)_280px] md:p-10">
            <div>
              <Link
                to="/"
                className="mb-6 inline-flex min-h-[44px] items-center gap-2 text-sm font-bold uppercase tracking-widest text-muted-foreground transition-colors hover:text-foreground"
              >
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                {t('legal.backToHome', 'Back to Home')}
              </Link>

              <div className="mb-5 inline-flex items-center border-2 border-border bg-primary px-4 py-2 text-xs font-black uppercase tracking-[0.3em] text-primary-foreground shadow">
                {copy.summaryLabel}
              </div>

              <h1 className="max-w-3xl text-[clamp(2.8rem,7vw,5.6rem)] leading-[0.9] text-foreground">
                {title}
              </h1>

              <p className="mt-6 max-w-2xl text-base font-medium leading-8 text-muted-foreground md:text-lg">
                {copy.intro}
              </p>
            </div>

            <div className="flex flex-col gap-4 border-2 border-border bg-background p-5 shadow-md">
              <div>
                <p className="text-xs font-black uppercase tracking-[0.28em] text-muted-foreground">
                  {t('legal.lastUpdated', 'Last updated')}
                </p>
                <p className="mt-2 text-2xl font-black text-foreground">{lastUpdated}</p>
              </div>

              <div className="border-t-2 border-border pt-4">
                <p className="text-xs font-black uppercase tracking-[0.28em] text-muted-foreground">
                  {copy.panelTitle}
                </p>
                <p className="mt-3 text-sm leading-7 text-muted-foreground">{copy.panelBody}</p>
              </div>

              <div className="border-t-2 border-border pt-4">
                <p className="text-xs font-black uppercase tracking-[0.28em] text-muted-foreground">
                  {copy.summaryLabel}
                </p>
                <p className="mt-3 text-sm font-bold leading-7 text-foreground">{copy.summaryValue}</p>
              </div>
            </div>
          </div>
        </header>

        <div className="mt-10 grid gap-8 lg:grid-cols-[220px_minmax(0,1fr)] lg:items-start">
          <aside className="border-2 border-border bg-card p-5 shadow-md lg:sticky lg:top-32">
            <p className="mb-4 text-xs font-black uppercase tracking-[0.28em] text-muted-foreground">
              {copy.navTitle}
            </p>
            <nav aria-label={copy.navTitle} className="space-y-2">
              {sections.map(section => (
                <a
                  key={section.id}
                  href={`#${section.id}`}
                  className="group flex items-start justify-between gap-3 border-2 border-transparent px-3 py-3 text-sm font-bold leading-6 text-muted-foreground transition-all hover:border-border hover:bg-background hover:text-foreground"
                >
                  <span>{section.title}</span>
                  <ArrowRight className="mt-1 h-4 w-4 shrink-0 transition-transform group-hover:translate-x-1" aria-hidden="true" />
                </a>
              ))}
            </nav>
          </aside>

          <div className="space-y-5">
            {sections.map(section => (
              <section
                key={section.id}
                id={section.id}
                className="border-4 border-border bg-card p-6 shadow-lg transition-transform duration-200 hover:-translate-y-1 md:p-8"
              >
                <div className="mb-5 flex items-start gap-4">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center border-2 border-border bg-primary text-lg font-black text-primary-foreground shadow">
                    {section.title.split('.')[0]}
                  </div>
                  <div className="min-w-0">
                    <h2 className="text-[clamp(1.7rem,4vw,2.8rem)] leading-[1.02] text-foreground">{section.title}</h2>
                  </div>
                </div>
                <p className="max-w-4xl text-base leading-8 text-muted-foreground md:text-lg">{section.body}</p>
              </section>
            ))}

            <section className="border-4 border-border bg-primary px-6 py-7 text-primary-foreground shadow-xl md:px-8">
              <p className="text-xs font-black uppercase tracking-[0.28em] opacity-80">{copy.noteTitle}</p>
              <p className="mt-3 max-w-4xl text-base font-bold leading-8 md:text-lg">{copy.noteBody}</p>
            </section>
          </div>
        </div>
      </article>
    </div>
  )
}
