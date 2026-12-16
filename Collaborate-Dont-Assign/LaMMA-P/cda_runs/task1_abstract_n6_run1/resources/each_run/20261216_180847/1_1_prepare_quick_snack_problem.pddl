(define (problem prepare_quick_snack_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    bread - object
    table - object
    counterTop - object
    diningTable - object
  )
  (:init
    (at robot1 counterTop)
    (at-location bread counterTop)
    (at-location table diningTable)
    (inaction robot1)
  )
  (:goal
    (and
      (on-table bread)
    )
  )
)