"""프레임워크 독립 비즈니스 엔진 (TDD 대상).

- types.py       : 판정·탐지·시각화가 공유하는 순수 데이터 타입
- zone_judge.py  : Point-in-Polygon 기반 위반 판정 (순수 함수)
- detector.py    : YOLO 추론 인터페이스 (Mocking 지원)
- visualizer.py  : 결과 BBox 및 폴리곤 오버레이 드로잉
"""
