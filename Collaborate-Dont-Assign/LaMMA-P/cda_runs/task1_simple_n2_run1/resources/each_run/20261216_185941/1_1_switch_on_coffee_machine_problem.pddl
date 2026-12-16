(define (problem switch_on_coffee_machine_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    coffeeMachine - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location coffeeMachine counterTop)
    (inaction robot1)
  )
  (:goal
    (and
      (switch-on robot1 coffeeMachine)
    )
  )
)