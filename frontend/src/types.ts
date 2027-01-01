export interface CatalogItem {
  code: string
  name: string
  desc: string
}

export interface Domain extends CatalogItem {
  subdomains: Subdomain[]
}

export interface Subdomain extends CatalogItem {
  domain_code: string
}

export interface Round {
  grading_in_progress?: boolean
  number: number
  cycle: number
  status: 'draft' | 'active' | 'closed'
}

export interface RoundConfig {
  cycle: number
  round_number: number
  subdomain_code: string
  mcq_count: number
  subjective_count: number
  created_at: string
  last_modified_at: string
}

export interface Question {
  id: string
  cycle: number
  round_number: number
  subdomain_code: string
  type: 'mcq' | 'subjective'
  question: string
  options: Record<string, string> | null
  correct: string | null
  timed: boolean
  time_seconds: number | null
}

export type QuestionInput = Omit<Question, 'id' | 'cycle' | 'round_number' | 'subdomain_code'> & {
  round: number
  subdomain: string
}

export interface Config {
  current_cycle: number
  flags: { enrollment_open: boolean; domain_selection_enabled: boolean }
}

export interface RoundResult {
  cycle: number
  round_number: number
  application_id: string
  user_id: string | null
  applicant_name: string | null
  subdomain_code: string | null
  score: number
  mcq_score?: number | null
  written_score?: number | null
  written_pending?: boolean
  mcq_pending?: boolean
  cutoff: number | null
  status: 'pending' | 'qualified' | 'disqualified'
}

export interface CutoffResult {
  round_number: number
  subdomain: string
  cutoff: number
  qualified: number
  disqualified: number
  skipped: number
}

export interface EnrollmentSettings {
  current_cycle: number
  quiz_grace_seconds: number
  enrollment_open: boolean
  domain_selection_enabled: boolean
  published_rounds: number[]
  last_modified_at?: string | null
}

export type SettingsPatch = Partial<Omit<EnrollmentSettings, 'last_modified_at'>>

export type AdminRole = 'admin' | 'god'
export interface Admin {
  role: AdminRole
  id: string
  name: string
  email: string
  created_at?: string
  last_modified_at?: string
}

export type StudentInput = { name: string; email: string; reg_no: string; mobile_no?: string }
export type Student = Omit<StudentInput, 'mobile_no'> & { id: string; mobile_no: string | null; username?: string | null }
export type ImportResultRow = { row: number; name: string; reg_no: string; email: string, status: string, reconciled?: boolean, user_id?: string | null, firebase_uid?: string | null, error?: string | null }
export type ImportResult = { created: number; skipped: number; errors: number; results: ImportResultRow[] }
export type Decision = 'in_progress' | 'accepted' | 'rejected'
export type Application = {
  id: string
  user_id: string
  domain_code: string
  subdomain_code: string
  status: Decision
  cycle: number
}
export type Candidate = { user_id: string; user: Student | null; applications: Application[]; cycle: number }
export type Summary = Application & { user: Student | null }
type Attempt = { started_at: string; expires_at: string | null; question_ids: string[] }
type Score = Pick<RoundResult, 'score' | 'status' | 'cutoff' | 'mcq_score' | 'written_score' | 'written_pending' | 'mcq_pending'>
export type Detail = Summary & {
  rounds: { number: number; status: Round['status']; attempt: Attempt | null; result: Score | null }[]
}
export type Submission = Summary & {
  responses: { id: string; question: Question | null; response: string }[]
  result: Score | null
  stale?: boolean
  evaluation_available_at?: string | null
}
export type Review = Submission & {
  mcq_grade?: { earned: number; possible: number; written_questions: number } | null
  round_number: number
  round_status: Round['status']
  attempt: Attempt | null
  published: boolean
  can_score: boolean
  mcq_grading_required?: boolean
  written_questions?: number
  mcq_possible?: number
}
export type Filters = Record<string, string>

export type Activity = {
  id: string
  actor_id: string
  actor: string
  role: AdminRole
  module: string
  action: string
  target: string
  status: 'success' | 'partial' | 'failed' | 'denied'
  created_at: string
  cycle: number | null
  round_number: number | null
  subdomain: string | null
  before: Record<string, unknown>
  after: Record<string, unknown>
  details: Record<string, unknown>
}
export type ActivityPage = { items: Activity[]; next_cursor: string | null }
export type ExportPreview = { students: number; rows: number; missing_profiles: number }
export type Page<T> = { items: T[]; page: number; total_pages: number; total: number; page_size: number }

export interface AccountCounts {
  students: number
  admins: number
}

export interface QuizStarts {
  cycle: number
  round_number: number | null
  counted_at: string | null
  total: number
  by_domain: Record<string, number>
}

export interface Api {
  login(isRestore: boolean): Promise<Admin>
  logs(filters: Filters): Promise<ActivityPage>
  log(id: string): Promise<Activity>
  admins(): Promise<Admin[]>
  addAdmin(input: Pick<Admin, 'name' | 'email'>): Promise<Admin>
  changeRole(target: Admin, role: AdminRole): Promise<void>
  logout(): Promise<void>
  candidates(filters: Filters): Promise<Page<Candidate>>
  previewContacts(filters: Filters): Promise<ExportPreview>
  exportContacts(filters: Filters): Promise<Blob>
  candidate(id: string): Promise<Candidate>
  students(filters: Filters): Promise<Page<Student>>
  saveStudent(input: Partial<StudentInput>, id?: string): Promise<Student>
  deleteStudent(id: string): Promise<void>
  importStudents(file: File): Promise<ImportResult>
  applications(filters: Filters): Promise<Page<Summary>>
  application(id: string): Promise<Detail>
  decide(id: string, status: Decision, expected: Decision): Promise<void>
  submissions(round: number, filters: Filters): Promise<Page<Submission>>
  review(id: string, round: number): Promise<Review>
  resetQuiz(id: string): Promise<void>
  config(): Promise<Config>
  counts(): Promise<AccountCounts>
  quizStarts(): Promise<QuizStarts>
  domains(): Promise<Domain[]>
  rounds(): Promise<Round[]>
  roundConfigs(round: number): Promise<RoundConfig[]>
  saveRoundConfig(round: number, code: string, mcq: number, subjective: number, version?: string): Promise<void>
  deleteRoundConfig(round: number, code: string, version: string): Promise<void>
  questions(round?: number, subdomain?: string): Promise<Question[]>
  saveDomain(value: CatalogItem, editing: boolean): Promise<void>
  deleteDomain(code: string): Promise<void>
  saveSubdomain(domainCode: string, value: CatalogItem, editing: boolean): Promise<void>
  deleteSubdomain(domainCode: string, code: string): Promise<void>
  createRound(number: number): Promise<void>
  updateRound(number: number, status: Round['status']): Promise<void>
  gradeMcqs(number: number): Promise<{grading_skipped: number}>
  deleteRound(number: number): Promise<void>
  saveQuestion(value: QuestionInput, id?: string): Promise<void>
  deleteQuestion(question: Question): Promise<void>
  results(round: number): Promise<RoundResult[]>
  userResults(round: number, userId: string): Promise<RoundResult[]>
  saveResult(round: number, applicationId: string, userId: string, score: number, kind?: 'written' | 'total'): Promise<void>
  firstScore(review: Review, score: number): Promise<void>
  applyCutoff(round: number, subdomain: string, cutoff: number): Promise<CutoffResult>
  settings(): Promise<EnrollmentSettings>
  saveSettings(settings: SettingsPatch, version?: string | null): Promise<EnrollmentSettings>
}

export class ApiError extends Error {
  readonly status: number

  readonly code?: string

  constructor(status: number, message: string, code?: string) {
    super(message)
    this.code = code
    this.name = 'ApiError'
    this.status = status
  }

  get endsSession() {
    return this.status === 401 || (this.status === 403 && this.code !== 'permission_denied')
  }
}
