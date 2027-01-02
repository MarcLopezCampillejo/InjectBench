import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'

// A delete button that asks first. button: the button; children: what the question explains below its title.
// Deleting removes what the button was on, and the dialog with it.
export function ConfirmDelete({ button, title, children, onOpen, onDelete }: {
  button: React.ReactElement
  title: string
  children: React.ReactNode
  onOpen?: () => void
  onDelete: () => void
}) {
  return (
    <AlertDialog onOpenChange={(open) => open && onOpen?.()}>
      <AlertDialogTrigger render={button} />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{children}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onDelete}>Delete</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
