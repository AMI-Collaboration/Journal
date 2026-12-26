# CDA 프로젝트 페이지 (GitHub Pages)

빌드 과정이 없는 정적 페이지입니다. 이 `docs/` 폴더가 그대로 GitHub Pages로 배포됩니다.

## 배포 설정

저장소 Settings → Pages → Source를 `Deploy from a branch`로 두고, 이 폴더가 있는 브랜치와 `/docs`를 선택합니다.
이후에는 `docs/` 안의 파일을 고쳐 push하면 자동으로 다시 배포됩니다.

## 로컬에서 보기

```
python -m http.server 8765 --bind 127.0.0.1 --directory docs
```

## 고칠 곳

| 무엇 | 어디 |
|---|---|
| 논문 제목, 저자, 소속, Paper/Code 링크 | `index.html`의 `<header>` (TODO 주석) |
| BibTeX | `index.html`의 `#cite` |
| 사례별 task, 로봇 구성, Joint Plan, 점수 | `assets/data.js`의 `CASES` |
| 평균 점수 표 | `assets/data.js`의 `AGG` |
| 시뮬레이션 결과 표, 영상 목록 | `assets/data.js`의 `SIM`, `VIDEOS` |

## 자료 출처

- 로봇 시점 이미지: `experiment/image/upscale/` (abstract task1 n_4, simple task4, mat_compound task3)
- 탑뷰: 리플레이 영상의 첫 프레임에서 잘라낸 것
- Joint Plan과 judge 점수: `experiment/results/final/run1/4robot/`
- 평균 점수: `results/final/run1`, `run3`의 abstract `judge.json` 평균
- 영상과 Exe/GCR/SR: `ai2thor_sim/screenshot/replay/`
