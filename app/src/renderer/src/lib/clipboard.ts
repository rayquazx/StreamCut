// Copy text (captions, hashtags) through the main process, with a short toast.
import i18n from '../i18n'
import { notifyError } from './notify'
import { useNotifications } from '../store/notifications'

export async function copyText(text: string, context = 'clipboard'): Promise<boolean> {
  try {
    if (window.streamcut?.writeClipboardText) await window.streamcut.writeClipboardText(text)
    else await navigator.clipboard.writeText(text)
    useNotifications.getState().push({ kind: 'info', text: i18n.t('common.copied'), context })
    return true
  } catch (err) {
    notifyError(err, context)
    return false
  }
}
