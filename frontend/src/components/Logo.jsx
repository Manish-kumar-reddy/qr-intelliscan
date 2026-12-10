import { cn } from '../lib/utils'

export function Logo({ className }) {
  return (
    <svg viewBox="0 0 32 32" className={cn('size-8', className)} aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#4F46E5" />
      <g fill="#fff">
        <rect x="7" y="7" width="7" height="7" rx="1.5" />
        <rect x="18" y="7" width="7" height="7" rx="1.5" />
        <rect x="7" y="18" width="7" height="7" rx="1.5" />
        <rect x="19" y="19" width="2.5" height="2.5" />
        <rect x="22.5" y="22.5" width="2.5" height="2.5" />
        <rect x="19" y="22.5" width="2.5" height="2.5" opacity=".6" />
        <rect x="22.5" y="19" width="2.5" height="2.5" opacity=".35" />
      </g>
    </svg>
  )
}
