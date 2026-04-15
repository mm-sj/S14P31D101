export default function ObjectsPage() {
  return (
    <div className="w-full h-full flex flex-col gap-4">
      <header className="flex justify-between items-center bg-zinc-900 p-4 rounded-xl border border-zinc-800 shrink-0">
        <div>
          <h1 className="text-xl font-bold">Objects Management</h1>
          <p className="text-sm text-zinc-400">물체 등록 및 정리 위치 지정</p>
        </div>
      </header>
      <div className="flex-1 bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center">
        <span className="text-zinc-500">물체 관리 / 캡처 인터페이스 영역</span>
      </div>
    </div>
  );
}
