(define (problem prepare_refreshments_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    coffeeMachine - object
    bread - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location coffeeMachine counterTop)
    (at-location bread counterTop)
    (inaction robot1)
  )
  (:goal
    (and
      (switch-on robot1 coffeeMachine)
      (sliced bread)
    )
  )
)