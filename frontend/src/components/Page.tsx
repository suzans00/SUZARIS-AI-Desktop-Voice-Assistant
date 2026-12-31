import type { ReactNode } from 'react'

export function Page({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[980px] px-6 pb-12 pt-8">
        <div className="mb-6 flex min-h-9 items-center justify-between gap-4">
          <h1 className="display text-[28px]">{title}</h1>
          {action}
        </div>
        {children}
      </div>
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="panel px-6 py-12 text-center">
      <p className="wide text-base">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-soft">{children}</p>}
    </div>
  )
}
