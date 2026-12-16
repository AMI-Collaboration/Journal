(define (problem prepare_drinks_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    drinks - object
    counterTop - object
    tray - object
  )
  (:init
    (at robot1 counterTop)
    (at-location drinks counterTop)
    (inaction robot1)
  )
  (:goal
    (and
      (at-location drinks tray)
    )
  )
)