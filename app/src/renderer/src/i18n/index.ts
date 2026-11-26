import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import ru from './ru.json'
import composition from './composition.ru.json'

export const resources = { ru: { translation: { ...ru, composition } } } as const
export const defaultLanguage = 'ru'

void i18n.use(initReactI18next).init({
  resources,
  lng: defaultLanguage,
  fallbackLng: defaultLanguage,
  interpolation: { escapeValue: false }, // React escapes already
})

export default i18n
