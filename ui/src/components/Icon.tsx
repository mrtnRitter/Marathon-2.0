import {
  Activity, Archive, ArchiveRestore, ArrowLeft, ArrowUpToLine, Blocks, ChartColumn, TriangleAlert, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, CircleHelp, CircleX, CircleDashed, Clock, Copy, Cpu, Download, Eye, EyeOff, ExternalLink, Files,
  Film, Folder, FolderInput, FolderOpen, GitBranch, LayoutDashboard, Lock, LockOpen, LogIn, MousePointerClick, Pause, Pencil, Play, Plus, RefreshCw, RotateCcw, Rocket, Save, Search, Square,
  ListOrdered, LogOut, MoveRight, Send, Server, Settings, ShieldCheck, Tag, GitMerge, SlidersHorizontal, TextCursorInput, Timer, Trash2, Undo2, Upload, Users, Workflow, X, type LucideIcon,
} from 'lucide-react'
import './Icon.css'

const icons: Record<string, LucideIcon> = {
  activity: Activity, alert: TriangleAlert, 'arrow-left': ArrowLeft, 'arrow-up': ArrowUpToLine, check: Check, timer: Timer, move: MoveRight,
  rename: TextCursorInput, 'list-ordered': ListOrdered, 'jobs-drain': Square, 'chevron-up': ChevronUp, 'chevron-down': ChevronDown, 'chevron-left': ChevronLeft,
  'chevron-right': ChevronRight, help: CircleHelp, cancel: CircleX, 'circle-dashed': CircleDashed, clock: Clock, copy: Copy, cpu: Cpu, eye: Eye, 'eye-off': EyeOff, files: Files,
  film: Film, tag: Tag, merge: GitMerge, module: Blocks, folder: Folder, 'folder-open': FolderOpen, 'folder-input': FolderInput, 'git-branch': GitBranch, dashboard: LayoutDashboard, blocks: Blocks, report: ChartColumn, download: Download, lock: Lock, 'lock-open': LockOpen, 'log-in': LogIn,
  'mouse-pointer-click': MousePointerClick, pause: Pause, pencil: Pencil, play: Play, stop: Square, plus: Plus, reprocess: RefreshCw, restore: RotateCcw, 'delete-forever': Trash2, rocket: Rocket, save: Save, search: Search,
  send: Send, server: Server, settings: Settings, presets: SlidersHorizontal, trash: Trash2, undo: Undo2, upload: Upload, workflow: Workflow, close: X, users: Users, 'log-out': LogOut,
  archive: Archive, 'archive-restore': ArchiveRestore, 'external-link': ExternalLink, 'shield-check': ShieldCheck,
}

export const icon_names: string[] = Object.keys(icons)

export type IconSize = 'sm' | 'md' | 'lg'

const red_icons: Partial<Record<string, LucideIcon>> = {
  'stop-red': Square, 'jobs-cancel-red': X, 'delete-forever': Trash2,
}

function CatWhiskers({ className, size, strokeWidth }: { className?: string; size?: number; strokeWidth?: number }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 5c.67 0 1.35.09 2 .26 1.78-2 5.03-2.84 6.42-2.26 1.4.58-.42 7-.42 7 .57 1.07 1 2.24 1 3.44C21 17.9 16.97 21 12 21s-9-3-9-7.56c0-1.25.5-2.4 1-3.44 0 0-1.89-6.42-.5-7 1.39-.58 4.72.23 6.5 2.23A9.04 9.04 0 0 1 12 5Z" />
      <path d="M8 14v.5" />
      <path d="M16 14v.5" />
      <path d="M11.25 16.25h1.5L12 17l-.75-.75Z" />
      <path d="M7.5 15.5 1.5 14.5" />
      <path d="M7.5 17 2 18.5" />
      <path d="M16.5 15.5 22.5 14.5" />
      <path d="M16.5 17 22 18.5" />
    </svg>
  )
}

function UsersPlus({ className, size, strokeWidth }: { className?: string; size?: number; strokeWidth?: number }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M15 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
      <path d="M16 14h2" />
      <path d="M20.5 17.5v5" />
      <path d="M18 20h5" />
    </svg>
  )
}

/** Renders a named icon with token sizing or a legacy pixel size. */
export function Icon({ name, size = 'sm' }: { name: string; size?: IconSize | number }) {
  const icon_props = typeof size === 'number' ? { size, strokeWidth: 1.75 } : { className: `icon icon-${size}` }
  if (name === 'cat') return <CatWhiskers {...icon_props} />
  if (name === 'users-plus') return <UsersPlus {...icon_props} />
  const red_icon = red_icons[name]
  const Component = red_icon ?? icons[name] ?? CircleHelp
  const class_name = red_icon ? [icon_props.className, 'text-error'].filter(Boolean).join(' ') : icon_props.className
  return <Component {...icon_props} className={class_name} aria-hidden />
}
