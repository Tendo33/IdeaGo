import { useTranslation } from 'react-i18next'
import { useUiLanguage } from '@/lib/i18n/language'
import { LegalDocument, type LegalPageCopy, type LegalSection } from './LegalDocument'

export function PrivacyPage() {
  const { t } = useTranslation()
  const isChinese = useUiLanguage() === 'zh'

  const pageCopy: LegalPageCopy = isChinese
    ? {
        intro: '这份说明介绍了 IdeaGo 会收集哪些数据、如何使用这些数据，以及您可以如何访问、导出或删除自己的信息。',
        panelTitle: '重点关注',
        panelBody: '如果您最关心个人信息边界，建议优先查看数据共享、数据保留和您的权利这三个部分。',
        navTitle: '章节导航',
        summaryLabel: '数据范围',
        summaryValue: '账户资料、查询内容、使用行为与结算相关信息',
        noteTitle: '隐私更新通知',
        noteBody: '当本政策出现重要更新时，我们会通过页面、站内通知或邮件告知您。最新版本始终以本页为准。',
      }
    : {
        intro:
          'This policy explains what IdeaGo collects, how the information is used, and how you can access, export, or delete your data.',
        panelTitle: 'What matters most',
        panelBody:
          'If you mainly care about data boundaries, start with Data Sharing, Data Retention, and Your Rights.',
        navTitle: 'Section map',
        summaryLabel: 'Data scope',
        summaryValue: 'Account details, queries, usage events, and billing-related records',
        noteTitle: 'Privacy update notice',
        noteBody:
          'When this policy changes in a material way, we will notify you through the page, in-app notices, or email. The latest version on this page is the current policy.',
      }

  const sections: LegalSection[] = [
    {
      id: 'collect',
      title: t('legal.privacy.collectTitle', '1. Information We Collect'),
      body: t(
        'legal.privacy.collect',
        'We collect information you provide when creating an account (email, display name), your search queries for generating reports, and standard usage analytics (page views, feature usage).',
      ),
    },
    {
      id: 'use',
      title: t('legal.privacy.useTitle', '2. How We Use Your Information'),
      body: t(
        'legal.privacy.use',
        'We use your information to provide and improve the Service, process payments, send important account notifications, and aggregate anonymized analytics.',
      ),
    },
    {
      id: 'storage',
      title: t('legal.privacy.storageTitle', '3. Data Storage & Security'),
      body: t(
        'legal.privacy.storage',
        'Your data is stored securely using Supabase (PostgreSQL) with row-level security. We use HTTPS for all communications and never store payment card details - billing is handled entirely by Stripe.',
      ),
    },
    {
      id: 'sharing',
      title: t('legal.privacy.sharingTitle', '4. Data Sharing'),
      body: t(
        'legal.privacy.sharing',
        'We do not sell your personal data. We may share data with: Stripe (payment processing), Supabase (database hosting), and AI model providers (for report generation - queries only, not personal info).',
      ),
    },
    {
      id: 'retention',
      title: t('legal.privacy.retentionTitle', '5. Data Retention'),
      body: t(
        'legal.privacy.retention',
        'Your reports and account data are retained as long as your account is active. Anonymous (non-authenticated) reports are automatically deleted after the configured TTL. You can delete your account and all associated data at any time from your profile settings.',
      ),
    },
    {
      id: 'rights',
      title: t('legal.privacy.rightsTitle', '6. Your Rights'),
      body: t(
        'legal.privacy.rights',
        'You have the right to access, export, correct, and delete your personal data. You can delete your account from the Profile page, which will permanently remove all your data.',
      ),
    },
    {
      id: 'cookies',
      title: t('legal.privacy.cookiesTitle', '7. Cookies'),
      body: t(
        'legal.privacy.cookies',
        'We use essential cookies for authentication sessions. We do not use third-party advertising or tracking cookies.',
      ),
    },
    {
      id: 'changes',
      title: t('legal.privacy.changesTitle', '8. Changes to This Policy'),
      body: t(
        'legal.privacy.changes',
        'We may update this privacy policy from time to time. We will notify you of significant changes via email or in-app notification.',
      ),
    },
    {
      id: 'contact',
      title: t('legal.privacy.contactTitle', '9. Contact'),
      body: t(
        'legal.privacy.contact',
        'For privacy-related questions, please contact us through the channels listed on our website.',
      ),
    },
  ]

  return (
    <LegalDocument
      title={t('legal.privacyTitle', 'Privacy Policy')}
      lastUpdated="2026-03-22"
      copy={pageCopy}
      sections={sections}
    />
  )
}
