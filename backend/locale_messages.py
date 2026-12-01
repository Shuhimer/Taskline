"""Request locale selection and translations for user-visible backend messages."""
import re

KOREAN = {
    "Preview unavailable.": "미리보기를 표시할 수 없습니다.",
    "Select a different destination project.": "다른 대상 프로젝트를 선택하세요.",
    "A request ID is required.": "요청 ID가 필요합니다.",
    "A task cannot be moved under itself or a descendant.": "자신이나 하위 태스크로 이동할 수 없습니다.",
    "A valid API token is required.": "유효한 API 토큰이 필요합니다.",
    "Add the member to scheduling before entering availability.": "일정 관리 대상에 포함한 후 입력하세요.",
    "Administrator access is required.": "관리자 권한이 필요합니다.",
    "Attachment not found.": "첨부파일을 찾을 수 없습니다.",
    "Attachments must be between 1 byte and 10 MB.": "첨부파일은 1바이트 이상 10MB 이하여야 합니다.",
    "Browser origins are not supported.": "브라우저 출처는 지원되지 않습니다.",
    "Cannot access the project.": "프로젝트에 접근할 수 없습니다.",
    "Change a task state: claim, release, complete, reject or reopen.": "태스크 상태를 가져오기, 반납, 완료, 반려 또는 다시 열기로 변경합니다.",
    "Check the shared LLM connection and response format.": "공통 LLM 연결 또는 응답 형식을 확인하세요.",
    "Children cannot be added to a rejected task.": "반려된 태스크에는 하위 태스크를 추가할 수 없습니다.",
    "Complete or release the active task first.": "진행 중인 작업을 먼저 완료하거나 반납하세요.",
    "Configure a shared LLM model on the server.": "서버에 공통 LLM 모델을 설정하세요.",
    "Create a task in the project. Provide body.title; optionally set parent_id, dates, priority and tag_ids in body.": "프로젝트에 태스크를 만듭니다. body.title을 제공하고 선택적으로 parent_id, 날짜, priority, tag_ids를 설정하세요.",
    "Create up to 500 tasks in one transaction. Optional depth creates a hierarchy in input order.": "한 트랜잭션에서 태스크를 최대 500개 만듭니다. 선택적 depth로 입력 순서에 따라 계층을 만듭니다.",
    "Editable comment not found.": "수정 가능한 댓글을 찾을 수 없습니다.",
    "Expected object params.": "params는 객체여야 합니다.",
    "Invalid JSON-RPC request.": "유효하지 않은 JSON-RPC 요청입니다.",
    "Invalid JSON.": "유효하지 않은 JSON입니다.",
    "Invalid tool or arguments for this scope.": "이 범위에서 유효하지 않은 도구 또는 인수입니다.",
    "List accessible projects and their IDs. Start here to choose a project.": "접근할 수 있는 프로젝트와 ID를 나열합니다. 여기서 프로젝트를 선택하세요.",
    "Method Not Allowed": "허용되지 않는 메서드입니다.",
    "Method not found.": "메서드를 찾을 수 없습니다.",
    "Missing required tool arguments.": "필수 도구 인수가 누락되었습니다.",
    "Not Found": "찾을 수 없습니다.",
    "Only active leaf tasks can be reassigned.": "진행 중인 최하위 작업만 재배정할 수 있습니다.",
    "Only administrators can edit another member’s roster.": "다른 멤버의 근무표는 관리자만 수정할 수 있습니다.",
    "Only completed or rejected leaf tasks can be deleted.": "완료 또는 반려된 최하위 작업만 삭제할 수 있습니다.",
    "Only leaf task status can be changed.": "최하위 태스크에서만 작업 상태를 바꿀 수 있습니다.",
    "Only tasks with the same parent can be reordered.": "같은 상위 태스크에 속한 작업끼리 순서를 바꿀 수 있습니다.",
    "Only the owner or a system administrator can transfer ownership.": "소유자 또는 전체 관리자만 이전할 수 있습니다.",
    "Path IDs must be positive integers.": "경로 ID는 양의 정수여야 합니다.",
    "Permission to create projects is required.": "프로젝트 생성 권한이 필요합니다.",
    "Please check the attachment name.": "첨부파일 이름을 확인하세요.",
    "Please check the email address.": "이메일 주소를 확인하세요.",
    "Please check your email address or password.": "이메일 또는 비밀번호를 확인하세요.",
    "Please sign in.": "로그인이 필요합니다.",
    "Project administrator access is required.": "프로젝트 관리자 권한이 필요합니다.",
    "Project developer access is required.": "프로젝트 개발자 권한이 필요합니다.",
    "Project not found.": "프로젝트를 찾을 수 없습니다.",
    "Project tag not found.": "프로젝트 태그를 찾을 수 없습니다.",
    "Public submissions must be top-level tasks.": "공개 접수는 최상위에 등록하세요.",
    "Read project members, tags and the task tree. Tasks are paged in groups of 25; use offset and task_count.": "프로젝트 멤버, 태그, 태스크 트리를 읽습니다. 태스크는 25개씩 표시됩니다. offset과 task_count를 사용하세요.",
    "Replaceable attachment not found.": "교체 가능한 첨부를 찾을 수 없습니다.",
    "Review the results. You can request the remaining work next.": "처리 내역을 확인하세요. 남은 작업은 이어서 요청할 수 있습니다.",
    "Select a different task.": "다른 태스크를 선택하세요.",
    "Select a member assigned to the project.": "프로젝트에 배정된 멤버를 선택하세요.",
    "Select a project member.": "프로젝트 멤버를 선택하세요.",
    "Select start and end dates in the same month.": "같은 달 안에서 시작일과 종료일을 선택하세요.",
    "Select tags registered in this project.": "이 프로젝트에 등록된 태그를 선택하세요.",
    "Set progress on a leaf task you are working on.": "본인이 진행 중인 최하위 작업에서 진행률을 입력하세요.",
    "Start with projects, then project_workspace. Use project_id from the results. Mutating tools apply immediately.": "projects 다음에 project_workspace를 사용하세요. 결과의 project_id를 사용하세요. 변경 도구는 즉시 적용됩니다.",
    "System administrator access is required.": "전체 관리자 권한이 필요합니다.",
    "System administrators can always create projects.": "전체 관리자는 항상 프로젝트를 생성할 수 있습니다.",
    "Tag not found.": "태그를 찾을 수 없습니다.",
    "Task not found.": "태스크를 찾을 수 없습니다.",
    "The due date must be on or after the planned start date.": "마감일은 계획 시작일 이후여야 합니다.",
    "The import file contains duplicate keys.": "가져오기 파일에 중복된 key가 있습니다.",
    "The last system administrator cannot be removed.": "마지막 전체 관리자 권한은 해제할 수 없습니다.",
    "The owner must be an administrator.": "소유자는 관리자여야 합니다.",
    "The owner must retain administrator access.": "소유자의 관리자 권한은 유지해야 합니다.",
    "The project owner cannot be removed.": "프로젝트 소유자는 해제할 수 없습니다.",
    "The registered account was not found.": "등록된 계정을 찾을 수 없습니다.",
    "The request has been processed.": "요청을 처리했습니다.",
    "The roster is disabled for this project.": "이 프로젝트의 근무표가 비활성화되어 있습니다.",
    "The signup code is invalid.": "가입 코드가 올바르지 않습니다.",
    "The task hierarchy contains a cycle.": "태스크의 상위 관계가 순환합니다.",
    "This email address is already registered.": "이미 가입한 이메일입니다.",
    "This tag name is already in use.": "이미 사용 중인 태그 이름입니다.",
    "This task is already assigned or completed.": "이미 배정되었거나 완료된 작업입니다.",
    "This task is already in progress.": "이미 진행 중인 작업입니다.",
    "Unknown or invalid tool arguments.": "알 수 없거나 유효하지 않은 도구 인수입니다.",
    "Unknown tool.": "알 수 없는 도구입니다.",
    "Unsupported MCP protocol version.": "지원되지 않는 MCP 프로토콜 버전입니다.",
    "You can only complete tasks you claimed.": "본인이 가져온 작업만 완료할 수 있습니다.",
    "You can only reject unassigned tasks or tasks you are working on.": "미배정 태스크 또는 본인이 진행 중인 태스크만 반려할 수 있습니다.",
    "You can only release tasks you are working on.": "본인이 진행 중인 작업만 반납할 수 있습니다.",
    "Your session has expired.": "로그인 세션이 만료되었습니다.",
    "depth and parent_key cannot be used together in the same file.": "depth와 parent_key는 같은 파일에서 함께 사용할 수 없습니다.",
    "offset must be a nonnegative integer.": "offset은 0 이상의 정수여야 합니다."
}

JAPANESE = {
    "Preview unavailable.": "プレビューを表示できません。",
    "Select a different destination project.": "別の移動先プロジェクトを選択してください。",
    "A request ID is required.": "リクエストIDが必要です。",
    "A task cannot be moved under itself or a descendant.": "タスクを自分自身または子孫の下に移動できません。",
    "A valid API token is required.": "有効なAPIトークンが必要です。",
    "Add the member to scheduling before entering availability.": "稼働状況を入力する前にメンバーをスケジュール管理の対象に追加してください。",
    "Administrator access is required.": "管理者権限が必要です。",
    "Attachment not found.": "添付ファイルが見つかりません。",
    "Attachments must be between 1 byte and 10 MB.": "添付ファイルは1バイト以上10MB以下にしてください。",
    "Browser origins are not supported.": "ブラウザーからのアクセスはサポートされていません。",
    "Cannot access the project.": "プロジェクトにアクセスできません。",
    "Change a task state: claim, release, complete, reject or reopen.": "タスクの状態を担当、返却、完了、却下、再開に変更します。",
    "Check the shared LLM connection and response format.": "共通LLMの接続と応答形式を確認してください。",
    "Children cannot be added to a rejected task.": "却下されたタスクには子タスクを追加できません。",
    "Complete or release the active task first.": "進行中のタスクを先に完了または返却してください。",
    "Configure a shared LLM model on the server.": "サーバーに共通のLLMモデルを設定してください。",
    "Create a task in the project. Provide body.title; optionally set parent_id, dates, priority and tag_ids in body.": "プロジェクトにタスクを作成します。body.titleを指定し、必要に応じてparent_id、日付、priority、tag_idsを設定してください。",
    "Create up to 500 tasks in one transaction. Optional depth creates a hierarchy in input order.": "1つのトランザクションで最大500件のタスクを作成します。depthを指定すると入力順に階層が作成されます。",
    "Editable comment not found.": "編集可能なコメントが見つかりません。",
    "Expected object params.": "paramsはオブジェクトである必要があります。",
    "Invalid JSON-RPC request.": "無効なJSON-RPCリクエストです。",
    "Invalid JSON.": "無効なJSONです。",
    "Invalid tool or arguments for this scope.": "この範囲では無効なツールまたは引数です。",
    "List accessible projects and their IDs. Start here to choose a project.": "アクセス可能なプロジェクトとそのIDを一覧表示します。ここからプロジェクトを選択してください。",
    "Method Not Allowed": "許可されていないメソッドです。",
    "Method not found.": "メソッドが見つかりません。",
    "Missing required tool arguments.": "必須のツール引数がありません。",
    "Not Found": "見つかりません。",
    "Only active leaf tasks can be reassigned.": "進行中の最下位タスクのみ再割り当てできます。",
    "Only administrators can edit another member’s roster.": "他のメンバーの勤務表は管理者のみ編集できます。",
    "Only completed or rejected leaf tasks can be deleted.": "完了または却下された最下位タスクのみ削除できます。",
    "Only leaf task status can be changed.": "最下位タスクの状態のみ変更できます。",
    "Only tasks with the same parent can be reordered.": "同じ親を持つタスク間のみ順序を変更できます。",
    "Only the owner or a system administrator can transfer ownership.": "オーナーまたはシステム管理者のみ所有権を移譲できます。",
    "Path IDs must be positive integers.": "パスIDは正の整数である必要があります。",
    "Permission to create projects is required.": "プロジェクトを作成する権限が必要です。",
    "Please check the attachment name.": "添付ファイル名を確認してください。",
    "Please check the email address.": "メールアドレスを確認してください。",
    "Please check your email address or password.": "メールアドレスまたはパスワードを確認してください。",
    "Please sign in.": "ログインしてください。",
    "Project administrator access is required.": "プロジェクト管理者権限が必要です。",
    "Project developer access is required.": "プロジェクトの開発者権限が必要です。",
    "Project not found.": "プロジェクトが見つかりません。",
    "Project tag not found.": "プロジェクトタグが見つかりません。",
    "Public submissions must be top-level tasks.": "公開受付は最上位タスクとして登録してください。",
    "Read project members, tags and the task tree. Tasks are paged in groups of 25; use offset and task_count.": "プロジェクトメンバー、タグ、タスクツリーを取得します。タスクは25件ずつ表示されます。offsetとtask_countを使用してください。",
    "Replaceable attachment not found.": "置き換え可能な添付ファイルが見つかりません。",
    "Review the results. You can request the remaining work next.": "処理結果を確認してください。残りの作業は続けて依頼できます。",
    "Select a different task.": "別のタスクを選択してください。",
    "Select a member assigned to the project.": "プロジェクトに参加しているメンバーを選択してください。",
    "Select a project member.": "プロジェクトメンバーを選択してください。",
    "Select start and end dates in the same month.": "開始日と終了日を同じ月内で選択してください。",
    "Select tags registered in this project.": "このプロジェクトに登録されたタグを選択してください。",
    "Set progress on a leaf task you are working on.": "自分が進行中の最下位タスクの進捗を入力してください。",
    "Start with projects, then project_workspace. Use project_id from the results. Mutating tools apply immediately.": "まずprojects、次にproject_workspaceを使用してください。結果のproject_idを使用してください。変更ツールは直ちに適用されます。",
    "System administrator access is required.": "システム管理者権限が必要です。",
    "System administrators can always create projects.": "システム管理者は常にプロジェクトを作成できます。",
    "Tag not found.": "タグが見つかりません。",
    "Task not found.": "タスクが見つかりません。",
    "The due date must be on or after the planned start date.": "期限日は開始予定日以降にしてください。",
    "The import file contains duplicate keys.": "インポートファイルに重複するキーがあります。",
    "The last system administrator cannot be removed.": "最後のシステム管理者の権限は解除できません。",
    "The owner must be an administrator.": "オーナーは管理者である必要があります。",
    "The owner must retain administrator access.": "オーナーの管理者権限は維持する必要があります。",
    "The project owner cannot be removed.": "プロジェクトオーナーは削除できません。",
    "The registered account was not found.": "登録済みのアカウントが見つかりません。",
    "The request has been processed.": "リクエストを処理しました。",
    "The roster is disabled for this project.": "このプロジェクトの勤務表は無効です。",
    "The signup code is invalid.": "登録コードが正しくありません。",
    "The task hierarchy contains a cycle.": "タスクの階層に循環があります。",
    "This email address is already registered.": "このメールアドレスは登録済みです。",
    "This tag name is already in use.": "このタグ名は既に使用されています。",
    "This task is already assigned or completed.": "このタスクは既に割り当て済みか完了しています。",
    "This task is already in progress.": "このタスクは既に進行中です。",
    "Unknown or invalid tool arguments.": "不明または無効なツール引数です。",
    "Unknown tool.": "不明なツールです。",
    "Unsupported MCP protocol version.": "サポートされていないMCPプロトコルのバージョンです。",
    "You can only complete tasks you claimed.": "自分が担当したタスクのみ完了できます。",
    "You can only reject unassigned tasks or tasks you are working on.": "未割り当てのタスクまたは自分が進行中のタスクのみ却下できます。",
    "You can only release tasks you are working on.": "自分が進行中のタスクのみ返却できます。",
    "Your session has expired.": "ログインセッションの有効期限が切れました。",
    "depth and parent_key cannot be used together in the same file.": "同じファイルでdepthとparent_keyを併用できません。",
    "offset must be a nonnegative integer.": "offsetは0以上の整数である必要があります。"
}

def language(header):
    """Choose the highest-priority supported language; default to English."""
    choices = []
    for order, item in enumerate((header or '').split(',')):
        parts = item.strip().split(';')
        tag = parts[0].strip().lower()
        quality = 1.0
        for part in parts[1:]:
            if part.strip().lower().startswith('q='):
                try:
                    quality = float(part.strip()[2:])
                except ValueError:
                    quality = 0
        if 0 < quality <= 1 and (tag == '*' or tag.split('-')[0] in ('en', 'ko', 'ja')):
            choices.append((-quality, order, tag.split('-')[0] if tag != '*' else 'en'))
    return min(choices)[2] if choices else 'en'

def translate(message, lang):
    if lang not in ('ko', 'ja') or not isinstance(message, str):
        return message
    translations = KOREAN if lang == 'ko' else JAPANESE
    if message in translations:
        return translations[message]
    match = re.fullmatch(r'No parent task exists for the depth in data row (\d+)\.', message)
    if match:
        return f'데이터 {match[1]}행의 depth에 해당하는 상위 태스크가 없습니다.' if lang == 'ko' else f'データ{match[1]}行のdepthに対応する親タスクがありません。'
    match = re.fullmatch(r'Parent task key not found: (.*)\.', message)
    if match:
        return f'상위 태스크 key를 찾을 수 없습니다. ({match[1]})' if lang == 'ko' else f'親タスクのキーが見つかりません。（{match[1]}）'
    return message
