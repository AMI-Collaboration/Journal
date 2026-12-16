(define (problem prepare_snacks_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    snacks - object
    tray - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location snacks counterTop)
    (at-location tray counterTop)
    ;; Assuming that inaction should not be present for actions to proceed:
    ;; Remove or comment out this line: (inaction robot1)
  )
  (:goal
    (and
      (at-location snacks tray)
    )
  )
)